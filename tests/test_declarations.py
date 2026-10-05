from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from notation_link.declarations import (
    CLOCK_ROLES, DEVICE_FIELDS, MAX_RUNTIME_JSON_BYTES, RUNTIME_SCHEMA,
    unknown_runtime_declaration, validate_runtime_declaration,
)
from notation_link.io import json_bytes, parse_json
from notation_machinelink import ingest, validate

ROOT = Path(__file__).resolve().parents[1]


class RuntimeDeclarationTests(unittest.TestCase):
    def setUp(self):
        self.declaration = unknown_runtime_declaration()

    def clock(self, **changes):
        value = {"id": "fixture-clock", "time_scale": "UTC",
                 "timestamp": "2026-01-01T12:00:03.001200+00:00", "uncertainty_s": None}
        value.update(changes)
        return value

    def test_unknown_is_valid_explicit_and_preserves_nulls(self):
        result = validate_runtime_declaration(self.declaration)
        self.assertIs(result, self.declaration)
        self.assertEqual(result["schema"], RUNTIME_SCHEMA)
        self.assertEqual(result["device"], dict.fromkeys(DEVICE_FIELDS))
        self.assertEqual(result["clocks"], dict.fromkeys(CLOCK_ROLES))
        self.assertEqual(result["permissions"], ["READ"])
        self.assertEqual(result["verification"], "UNVERIFIED")
        self.assertEqual(result["identity_authentication"], "not_established")
        self.assertEqual(result["states"], {"procedure_qualified": False, "physical_hardware_verified": False})
        self.assertEqual(parse_json(json_bytes(result)), result)

    def test_factory_returns_independent_nested_values(self):
        original = unknown_runtime_declaration()
        changed = unknown_runtime_declaration()
        for name in ("device", "permissions", "clocks", "states"):
            self.assertIsNot(original[name], changed[name])
        changed["device"]["device_id"] = "new-label"
        changed["clocks"]["device"] = self.clock()
        changed["permissions"].append("CONTROL")
        changed["states"]["physical_hardware_verified"] = True
        self.assertEqual(original, unknown_runtime_declaration())

    def test_validation_does_not_copy_or_mutate_known_values(self):
        self.declaration["device"].update({name: "declared-" + name for name in DEVICE_FIELDS})
        self.declaration["clocks"]["acquisition"] = self.clock(uncertainty_s=0.125)
        snapshot = deepcopy(self.declaration)
        clock = self.declaration["clocks"]["acquisition"]
        self.assertIs(validate_runtime_declaration(self.declaration), self.declaration)
        self.assertIs(self.declaration["clocks"]["acquisition"], clock)
        self.assertEqual(self.declaration, snapshot)
        # Validation is not a promise of Python object immutability.
        self.declaration["device"]["device_id"] = "later-caller-edit"
        self.assertNotEqual(snapshot, self.declaration)

    def test_example_and_capture_are_independent(self):
        value = parse_json((ROOT / "examples/runtime.json").read_bytes())
        capture = ingest(ROOT / "examples/recorded_scale.csv", ROOT / "examples/metadata.json")
        before = json_bytes(capture)
        validate_runtime_declaration(value)
        self.assertEqual(json_bytes(validate(capture)), before)
        value["device"]["device_id"] = "different-caller-label"
        value["clocks"]["acquisition"]["timestamp"] = "2026-01-01T13:00:03+01:00"
        validate_runtime_declaration(value)
        self.assertEqual(json_bytes(capture), before)

    def test_no_permission_or_verification_promotion(self):
        changes = [lambda d: d.update(permissions=[]),
                   lambda d: d.update(permissions="READ"),
                   lambda d: d.update(permissions=["READ", "READ"]),
                   lambda d: d.update(verification="VERIFIED"),
                   lambda d: d.update(identity_authentication="authenticated")]
        for permission in ("CONFIGURE", "CALIBRATE", "UPDATE", "CONTROL"):
            changes.append(lambda d, p=permission: d.update(permissions=["READ", p]))
        for state in ("procedure_qualified", "physical_hardware_verified"):
            for invalid in (True, 0, None, "false"):
                changes.append(lambda d, s=state, v=invalid: d["states"].update({s: v}))
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                value = deepcopy(self.declaration)
                change(value)
                with self.assertRaises(ValueError):
                    validate_runtime_declaration(value)

    def test_wrong_schema_and_non_json_types_refuse(self):
        for value in (None, [], "runtime", True, 1, object(), {1: "invalid key"}):
            with self.subTest(type=type(value)), self.assertRaises(ValueError):
                validate_runtime_declaration(value)
        for schema in ("notation.link.runtime.v2", None, [], {}, 1):
            value = deepcopy(self.declaration)
            value["schema"] = schema
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                validate_runtime_declaration(value)
        self.declaration["permissions"] = ("READ",)
        with self.assertRaises(ValueError):
            validate_runtime_declaration(self.declaration)

    def test_missing_and_extra_fields_refuse_at_every_level(self):
        self.declaration["clocks"]["device"] = self.clock()
        paths = [(), ("device",), ("clocks",), ("states",), ("clocks", "device")]
        for path in paths:
            for mode in ("extra", "missing"):
                value = deepcopy(self.declaration)
                target = value
                for name in path:
                    target = target[name]
                if mode == "extra":
                    target["unsupported"] = None
                else:
                    target.pop(next(iter(target)))
                with self.subTest(path=path, mode=mode), self.assertRaises(ValueError):
                    validate_runtime_declaration(value)

    def test_device_fields_reject_empty_or_wrong_types(self):
        for field in DEVICE_FIELDS:
            for invalid in ("", " \t\n", 123, True, [], {}, "x" * 4097):
                value = deepcopy(self.declaration)
                value["device"][field] = invalid
                with self.subTest(field=field, type=type(invalid)), self.assertRaises(ValueError):
                    validate_runtime_declaration(value)

    def test_clock_roles_are_separate_and_optional(self):
        for role in CLOCK_ROLES:
            value = deepcopy(self.declaration)
            value["clocks"][role] = self.clock(id=role + "-clock")
            validate_runtime_declaration(value)
            for other in set(CLOCK_ROLES) - {role}:
                self.assertIsNone(value["clocks"][other])
        for invalid in (False, 0, "clock", []):
            value = deepcopy(self.declaration)
            value["clocks"]["device"] = invalid
            with self.subTest(type=type(invalid)), self.assertRaises(ValueError):
                validate_runtime_declaration(value)

    def test_clock_text_fields_require_nonempty_strings(self):
        for field in ("id", "time_scale", "timestamp"):
            for invalid in (None, "", " \n", 1767268803, True, [], {}, "x" * 4097):
                value = deepcopy(self.declaration)
                value["clocks"]["device"] = self.clock(**{field: invalid})
                with self.subTest(field=field, type=type(invalid)), self.assertRaises(ValueError):
                    validate_runtime_declaration(value)

    def test_utc_requires_offset_and_preserves_original_precision(self):
        for time_scale in ("UTC", "utc", " UTC "):
            for original in ("2026-01-01T12:00:03Z", "2026-01-01T14:00:03.001200+02:00"):
                value = deepcopy(self.declaration)
                value["clocks"]["acquisition"] = self.clock(time_scale=time_scale, timestamp=original)
                validate_runtime_declaration(value)
                self.assertEqual(value["clocks"]["acquisition"]["timestamp"], original)
                self.assertEqual(value["clocks"]["acquisition"]["time_scale"], time_scale)
            for invalid in ("2026-01-01", "2026-01-01T12:00:03", "2026-02-30T12:00:03Z",
                            "1767268803000", "not-a-time", "2026-01-01T12:00:03+25:00"):
                value = deepcopy(self.declaration)
                value["clocks"]["acquisition"] = self.clock(time_scale=time_scale, timestamp=invalid)
                with self.subTest(scale=time_scale, timestamp=invalid), self.assertRaises(ValueError):
                    validate_runtime_declaration(value)

    def test_non_utc_time_scales_are_opaque_not_converted(self):
        for scale, original in (("GPS", "week=2399;sow=129618.125"),
                                ("TAI", "2026-01-01T12:00:40.000000000"),
                                ("device_ticks", "ticks=18446744073709551615;hz=1000000"),
                                ("vendor-clock", "original opaque clock text")):
            value = deepcopy(self.declaration)
            value["clocks"]["device"] = self.clock(time_scale=scale, timestamp=original)
            before = deepcopy(value)
            validate_runtime_declaration(value)
            self.assertEqual(parse_json(json_bytes(value)), before)

    def test_uncertainty_seconds_keeps_unknown_zero_and_finite_values(self):
        for uncertainty in (None, 0, 0.0, -0.0, 0.000125, 12, 1.7976931348623157e308):
            value = deepcopy(self.declaration)
            value["clocks"]["gateway"] = self.clock(uncertainty_s=uncertainty)
            validate_runtime_declaration(value)
            self.assertIs(value["clocks"]["gateway"]["uncertainty_s"], uncertainty)

    def test_uncertainty_rejects_boolean_nonfinite_negative_and_huge_int(self):
        for invalid in (False, True, -1, -0.001, float("nan"), float("inf"), -float("inf"),
                        10 ** 10000, "0.01", [], {}):
            value = deepcopy(self.declaration)
            value["clocks"]["gateway"] = self.clock(uncertainty_s=invalid)
            with self.subTest(type=type(invalid)), self.assertRaises(ValueError):
                validate_runtime_declaration(value)

    def test_timestamp_units_cannot_be_added_or_coerced(self):
        for updates in ({"timestamp": 1767268803000}, {"timestamp_unit": "ms"},
                        {"uncertainty_ms": 12}, {"uncertainty_s": "12 ms"}):
            value = deepcopy(self.declaration)
            value["clocks"]["acquisition"] = self.clock(**updates)
            with self.subTest(fields=list(updates)), self.assertRaises(ValueError):
                validate_runtime_declaration(value)

    def test_declared_text_is_bounded_in_characters_and_serialized_bytes(self):
        value = deepcopy(self.declaration)
        value["device"]["device_id"] = "x" * 4096
        validate_runtime_declaration(value)
        for field in DEVICE_FIELDS:
            value["device"][field] = "\U0001f30d" * 4096
        self.assertGreater(len(json_bytes(value)), MAX_RUNTIME_JSON_BYTES)
        with self.assertRaises(ValueError):
            validate_runtime_declaration(value)

    def test_invalid_unicode_becomes_value_error(self):
        self.declaration["device"]["device_id"] = "unpaired-\ud800"
        with self.assertRaises(ValueError):
            validate_runtime_declaration(self.declaration)

    def test_nested_and_cyclic_values_refuse_without_recursion_error(self):
        nested = None
        for _ in range(30):
            nested = [nested]
        self.declaration["device"]["device_id"] = nested
        with self.assertRaises(ValueError):
            validate_runtime_declaration(self.declaration)
        self.declaration["device"]["device_id"] = self.declaration
        with self.assertRaises(ValueError):
            validate_runtime_declaration(self.declaration)

    def test_invalid_shape_is_rejected_before_recursive_serialization(self):
        nested = [None]
        for _ in range(10):
            nested = [nested] * 100
        self.declaration["device"]["device_id"] = nested
        with patch("notation_link.declarations.json_bytes") as serialize:
            with self.assertRaises(ValueError):
                validate_runtime_declaration(self.declaration)
        serialize.assert_not_called()

    def test_invalid_validation_does_not_mutate_input(self):
        self.declaration["clocks"]["device"] = self.clock(timestamp="timezone-missing")
        original = deepcopy(self.declaration)
        with self.assertRaises(ValueError):
            validate_runtime_declaration(self.declaration)
        self.assertEqual(self.declaration, original)


if __name__ == "__main__":
    unittest.main()
