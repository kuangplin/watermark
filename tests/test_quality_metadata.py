"""Verify layer-owned quality declarations and their archived SQL inputs."""

from __future__ import annotations

import typing
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.contracts import column_pii, pipeline_tags, read_contract, validate
from harness.metadata import parse_yaml, yaml_text
from pipelines.common.product_layout import (
    custom_check_paths,
    effective_layer_sql,
    generated_files,
    layer_checks,
    layer_schema,
    read_files,
)
from tests.product_fixture import write_product

EQUIPMENT = Path(__file__).resolve().parents[1] / "demo/equipment/contracts/equipment/contract.yaml"


class QualityMetadataTests(unittest.TestCase):
    """Check accepted and rejected quality declarations in a product bundle."""

    def setUp(self) -> None:
        """Create editable raw quality metadata for the equipment contract."""
        self.contract = read_contract(EQUIPMENT)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        write_product(self.root, self.contract)
        self.folder = self.root / "pipelines/raw/equipment"
        self.layer = self.folder / "layer.yaml"
        self.metadata = parse_yaml(self.layer.read_text())

    def bundle(self) -> typing.Any:
        """Persist the modified metadata and read the resulting product files."""
        self.layer.write_text(yaml_text(self.metadata))
        return read_files(self.root, self.contract, require_models=False)

    def test_legacy_defaults_and_nullable_field_keep_original_sql_bytes(self) -> None:
        """Derive nullable runtime SQL from an older required schema while retaining its archived bytes."""
        default = self.metadata.pop("schema")
        self.assertEqual(layer_schema(self.contract, "raw", self.metadata), default)
        legacy = self.bundle()
        self.assertEqual(legacy[str(self.layer.relative_to(self.root))], self.layer.read_text())
        default["temperature"]["required"] = False
        self.metadata["schema"] = default
        self.bundle()
        ddl = (self.folder / "ddl.sql").read_text()
        check = (self.folder / "checks.sql").read_text()
        actual = effective_layer_sql(self.contract, "raw", self.metadata, ddl, check)
        self.assertIn('"temperature" BIGINT NOT NULL', ddl)
        self.assertNotIn('"temperature" BIGINT NOT NULL', actual[0])
        self.assertNotIn('"temperature" IS NULL', actual[1])
        derived = generated_files(self.contract, {"raw": default})
        for filename, text in zip(("ddl.sql", "checks.sql"), actual):
            self.assertEqual(derived[f"pipelines/raw/equipment/{filename}"], text)
            (self.folder / filename).write_text(text)
        self.bundle()
        (self.folder / "checks.sql").write_text("SELECT 0")
        with self.assertRaisesRegex(ValueError, "checks.sql"):
            self.bundle()

    def test_incomplete_or_contract_changing_schemas_fail(self) -> None:
        """Reject layer declarations that omit contract columns or alter their agreed meaning."""
        for column, field in (
            ("site", {"type": "DATE", "required": True}),
            ("site", {"type": "VARCHAR", "required": 1}),
            ("reading_id", {"type": "VARCHAR", "required": False}),
        ):
            with self.subTest(field=field):
                schema = {**self.metadata["schema"], column: field}
                with self.assertRaises(ValueError):
                    layer_schema(self.contract, "raw", {"schema": schema})
        del self.metadata["schema"]["site"]
        with self.assertRaisesRegex(ValueError, "missing.*site"):
            self.bundle()

    def test_custom_sql_is_archived_verbatim_and_cannot_be_redirected(self) -> None:
        """Pin custom quality SQL byte-for-byte and reject symlinks out of its directory."""
        self.metadata["custom_checks"] = [{"name": "positive", "sql": "checks/range.sql"}]
        sql = self.folder / "checks/range.sql"
        with self.assertRaisesRegex(ValueError, "Missing.*range.sql"):
            self.bundle()
        sql.parent.mkdir()
        data = b"SELECT *\r\nFROM raw_equipment WHERE temperature < 0;\r\n"
        sql.write_bytes(data)
        files = self.bundle()
        relative = str(sql.relative_to(self.root))
        self.assertEqual(custom_check_paths(self.contract, files), {relative})
        self.assertEqual(files[relative].encode(), data)
        sql.unlink()
        sql.symlink_to(self.folder / "checks.sql")
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.bundle()

    def test_custom_paths_names_and_shape_are_validated(self) -> None:
        """Require unique check identities, confined SQL paths and the approved rule shape."""
        rule = {"name": "range_ok", "sql": "checks/range.sql"}
        for rules in (
            None,
            [rule, rule],
            [rule, {**rule, "name": "another"}],
            [{**rule, "name": "schema_type_site"}],
            [{**rule, "sql": "checks/../checks.sql"}],
            [{**rule, "sql": "/checks/range.sql"}],
            [{"name": "range_ok"}],
        ):
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                layer_checks({"custom_checks": rules})

    def test_contract_examples_can_include_only_nonkey_nulls(self) -> None:
        """Permit null sample values only outside the declared business key."""
        row = self.contract["cases"][0]["deliveries"][0][0]
        row[-1] = None
        validate(self.contract)
        row[0] = None
        with self.assertRaisesRegex(ValueError, "reading_id"):
            validate(self.contract)


class ContractMetadataTests(unittest.TestCase):
    """Validate descriptive tags and PII annotations without changing column types."""

    def setUp(self) -> None:
        """Load an existing v2 contract to exercise the same parser as registration."""
        self.contract = read_contract(EQUIPMENT)

    def test_accepts_tags_and_separate_input_and_output_annotations(self) -> None:
        """Preserve all three classifications and permit independent input and output annotations."""
        self.contract["tags"] = ["operations", "equipment-readings"]
        self.contract["column_metadata"] = {
            "reading_id": {
                "pii": "unclassified",
                "description": "Lookup relationship not yet reviewed.",
            },
            "site": {
                "pii": "pii",
                "description": "Test case for a site value that identifies a person.",
            },
        }
        self.contract["output"]["column_metadata"] = {
            "site": {
                "pii": "non_pii",
                "description": "Test case for a shared facility label.",
            }
        }
        self.assertEqual(validate(self.contract), self.contract)

    def test_description_only_and_reviewed_classification_basis(self) -> None:
        """Resolve declared classification evidence and default descriptions alone to unknown."""
        self.contract["column_metadata"] = {
            "reading_id": {
                "description": "Stable identifier.",
                "pii_basis": "indirect_identifier",
            },
            "site": {"description": "Site name."},
            "temperature": {
                "description": "Temperature reading.",
                "pii_basis": "reviewed_non_identifying",
            },
        }
        metadata = validate(self.contract)["column_metadata"]
        self.assertEqual(column_pii(metadata["reading_id"]), "pii")
        self.assertEqual(column_pii(metadata["site"]), "unclassified")
        self.assertEqual(column_pii(metadata["temperature"]), "non_pii")
        self.assertEqual(column_pii({}), "unclassified")

    def test_rejects_claim_contradicting_classification_basis(self) -> None:
        """Prevent a direct identifier from being declared non-PII."""
        self.contract["column_metadata"] = {
            "site": {
                "description": "Personal identifier.",
                "pii": "non_pii",
                "pii_basis": "direct_identifier",
            }
        }
        with self.assertRaisesRegex(ValueError, "classification conflicts"):
            validate(self.contract)

    def test_governance_tags_never_assume_missing_classification_is_safe(self) -> None:
        """Derive true, false, or unknown across all input and output declarations."""
        self.contract["governance"] = {"owner": "retail-data", "criticality": "P2"}
        self.contract["tags"] = ["retail"]
        validate(self.contract)
        summary = pipeline_tags(self.contract)
        self.assertEqual(
            summary,
            {
                "tags": ["retail"],
                "owner": "retail-data",
                "criticality": "P2",
                "contains_pii": None,
            },
        )
        for scope in (self.contract, self.contract["output"]):
            scope["column_metadata"] = {
                name: {
                    "description": "Reviewed.",
                    "pii_basis": "reviewed_non_identifying",
                }
                for name in scope["columns"]
            }
        self.assertIs(pipeline_tags(validate(self.contract))["contains_pii"], False)
        self.contract["column_metadata"]["reading_id"]["pii_basis"] = "indirect_identifier"
        self.assertIs(pipeline_tags(validate(self.contract))["contains_pii"], True)

    def test_governance_validates_owner_priority_and_rejects_manual_pii_override(self) -> None:
        """Keep operations metadata structured and the PII summary derived."""
        for governance in (
            {"owner": " ", "criticality": "P2"},
            {"owner": "retail-data", "criticality": "P5"},
            {"owner": "retail-data", "criticality": "P2", "contains_pii": False},
        ):
            with (
                self.subTest(governance=governance),
                self.assertRaisesRegex(ValueError, "governance"),
            ):
                validate({**self.contract, "governance": governance})

    def test_rejects_invalid_tags(self) -> None:
        """Require a list of unique, lowercase tags."""
        for tags in (
            "operations",
            ["Operations"],
            ["operations", "operations"],
            [None],
            [""],
        ):
            with (
                self.subTest(tags=tags),
                self.assertRaisesRegex(ValueError, "contract.tags"),
            ):
                validate({**self.contract, "tags": tags})

    def test_rejects_invalid_column_annotations(self) -> None:
        """Reject undeclared columns, unknown classifications and missing or blank descriptions."""
        valid = {"pii": "pii", "description": "Identifies an individual."}
        annotations: object
        for annotations in (
            {"not_a_column": valid},
            {"site": {**valid, "pii": "maybe"}},
            {"site": {**valid, "pii": ["pii"]}},
            {"site": {**valid, "description": " "}},
            {"site": {"pii": "pii"}},
            [],
        ):
            with (
                self.subTest(annotations=annotations),
                self.assertRaisesRegex(ValueError, "input.column_metadata"),
            ):
                validate({**self.contract, "column_metadata": annotations})
        self.contract["output"]["column_metadata"] = {"reading_id": valid}
        with self.assertRaisesRegex(ValueError, "output.column_metadata"):
            validate(self.contract)
