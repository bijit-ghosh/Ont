"""Recover the PR number from a trusted delivery claim without remote writes."""
import argparse
import json
from pathlib import Path

from ont.integrations.delivery import GitHubDelivery, SHA


def recover(path, repository, commit):
    if path.is_symlink() or not path.is_file() or not SHA.fullmatch(commit):
        raise ValueError("Expected a regular journal and full commit")
    record = json.loads(path.read_bytes())
    if (not isinstance(record, dict)
            or set(record) != {"version", "repository", "commit", "branch", "base"}
            or type(record["version"]) is not int or record["version"] != 1
            or record["repository"] != repository or record["commit"] != commit
            or not isinstance(record["branch"], str) or not isinstance(record["base"], str)):
        raise ValueError("Delivery journal mismatch or incomplete record")
    delivery = GitHubDelivery(repository, [repository])
    result = delivery.reconcile(record["branch"], record["base"], expected_commit=commit)
    if result is None:
        raise RuntimeError("Delivery still unresolved. Preserve the claim and do not retry publication.")
    return {**result, "commit": commit}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("repository")
    parser.add_argument("commit")
    args = parser.parse_args()
    print(json.dumps(recover(args.journal, args.repository, args.commit), sort_keys=True))
