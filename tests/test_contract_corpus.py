import hashlib
import json
import subprocess
import sys

import pytest


def run(*args, success=True):
    result = subprocess.run(
        [sys.executable, "-m", "contract_corpus", *map(str, args)],
        capture_output=True, encoding="utf-8",
    )
    assert (result.returncode == 0) == success, result.stderr
    return result


def test_offline_build_is_reproducible_and_preserves_original_offsets(tmp_path):
    first, second = (tmp_path / name for name in ("first", "second"))
    for path in (first, second):
        run("build", "--output", path, "--synthetic-only", "--seed", 19)
        run("verify", path)

    assert {p.name for p in first.iterdir()} == {p.name for p in second.iterdir()}
    assert all(p.read_bytes() == (second / p.name).read_bytes() for p in first.iterdir())
    docs = [json.loads(line) for line in (first / "documents.jsonl").read_text(encoding="utf-8").splitlines()]
    clauses = [clause for doc in docs for clause in doc["clauses"]]
    assert {doc["kind"] for doc in docs} == {"sales", "service", "lease"}
    assert {doc["split"] for doc in docs} == {"train", "validation", "test"}
    assert {e["label"] for c in clauses for e in c["entities"]} == {
        "PARTY", "AMOUNT", "DATE", "DURATION", "RATIO", "SUBJECT", "LOCATION"
    }
    assert any({"PAYMENT", "BREACH"} <= set(c["labels"]) for c in clauses)
    for doc in docs:
        for clause in doc["clauses"]:
            assert doc["text"][clause["start"]:clause["end"]] == clause["text"]
            for entity in clause["entities"]:
                assert doc["text"][entity["start"]:entity["end"]] == entity["text"]
                start = entity["start"] - clause["start"]
                assert clause["bio"][start] == f"B-{entity['label']}"
    for family in {doc["family"] for doc in docs}:
        assert len({doc["split"] for doc in docs if doc["family"] == family}) == 1


@pytest.mark.parametrize(("problem", "message"), [
    ("offset", "分段"), ("overlap", "重叠"), ("bio", "BIO"), ("split", "划分"), ("ambiguity", "歧义"),
])
def test_verification_rejects_semantically_invalid_data_even_with_updated_digest(tmp_path, problem, message):
    output = tmp_path / "dataset"
    run("build", "--output", output, "--synthetic-only")
    manifest_path = output / "manifest.json"
    documents_path = output / "documents.jsonl"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows = documents_path.read_text(encoding="utf-8").splitlines()
    doc = json.loads(rows[0])
    clause = doc["clauses"][0]
    if problem == "offset":
        clause["end"] -= 1
    elif problem == "overlap":
        clause["entities"].insert(1, clause["entities"][0].copy())
    elif problem == "bio":
        clause["bio"][0] = "I-PARTY"
    elif problem == "split":
        doc["split"] = next(split for split in ("train", "validation", "test") if split != doc["split"])
    elif problem == "ambiguity":
        offset = len(doc["text"]) + 1
        duplicate = {**clause, "id": f"{doc['id']}:{len(doc['clauses']):03}",
                     "start": offset, "end": offset + len(clause["text"]), "labels": ["PAYMENT"]}
        duplicate["entities"] = [
            {**entity, "start": entity["start"] + offset, "end": entity["end"] + offset}
            for entity in clause["entities"]
        ]
        doc["text"] += "\n" + duplicate["text"]
        doc["clauses"].append(duplicate)
    rows[0] = json.dumps(doc, ensure_ascii=False)
    documents_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    manifest["files"]["documents.jsonl"] = hashlib.sha256(documents_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert message in run("verify", output, success=False).stderr


@pytest.mark.parametrize(("field", "invalid"), [
    ("offset_unit", "utf8_byte"),
    ("entity_labels", []),
    ("clause_labels", ["PAYMENT"]),
    ("variants_per_synthetic_family", 4),
])
def test_verify_rejects_incorrect_manifest_metadata(tmp_path, field, invalid):
    output = tmp_path / "dataset"
    run("build", "--output", output, "--synthetic-only", "--variants", 2)
    path = output / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[field] = invalid
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "清单" in run("verify", output, success=False).stderr
