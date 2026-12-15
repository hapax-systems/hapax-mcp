"""Pin the access boundary of the base-repository Dependabot workflow."""

import json
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).parents[1] / ".github/workflows/dependabot-auto-merge.yml"
AUTHOR = "github.event.pull_request.user.login == 'dependabot[bot]'"
REPOSITORY = "github.repository == 'hapax-systems/hapax-mcp'"
UPDATE = "needs.metadata.outputs.update-type"


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        assert key not in result, f"duplicate workflow key: {key}"
        result[key] = value
    return result


@pytest.fixture
def workflow():
    # JSON is a YAML subset. Keep the workflow parseable without a new CI dependency.
    return json.loads(WORKFLOW.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys)


def test_only_dependabot_prs_are_classified(workflow):
    assert workflow["on"] == "pull_request_target"
    metadata = workflow["jobs"]["metadata"]
    assert metadata["if"] == f"{AUTHOR} && {REPOSITORY}"
    assert metadata["outputs"] == {"update-type": "${{ steps.metadata.outputs.update-type }}"}
    assert metadata["steps"] == [
        {
            "id": "metadata",
            "uses": "dependabot/fetch-metadata@25dd0e34f4fe68f24cc83900b1fe3fe149efef98",
            "with": {"github-token": "${{ secrets.GITHUB_TOKEN }}"},
        }
    ]


def test_only_the_required_jobs_get_write_access(workflow):
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert set(jobs) == {"metadata", "auto-merge", "label-major"}
    assert jobs["metadata"]["permissions"] == {"pull-requests": "read"}
    assert jobs["auto-merge"]["permissions"] == {"contents": "write", "pull-requests": "write"}
    assert jobs["label-major"]["permissions"] == {"pull-requests": "write"}


@pytest.mark.parametrize("name", ["auto-merge", "label-major"])
def test_writers_require_the_pr_author_and_successful_classification(workflow, name):
    job = workflow["jobs"][name]
    assert job["needs"] == "metadata"
    if name == "auto-merge":
        allowed = (
            f"({UPDATE} == 'version-update:semver-minor' || "
            f"{UPDATE} == 'version-update:semver-patch')"
        )
    else:
        allowed = f"{UPDATE} == 'version-update:semver-major'"
    assert job["if"] == f"{AUTHOR} && {REPOSITORY} && {allowed}"
    assert all("uses" not in step for step in job["steps"])


def test_merge_targets_the_classified_head_and_labels_cannot_merge(workflow):
    jobs = workflow["jobs"]
    target = {
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "GH_REPO": "${{ github.repository }}",
        "PR_NUMBER": "${{ github.event.pull_request.number }}",
    }
    (merge,) = jobs["auto-merge"]["steps"]
    assert merge["env"] == {**target, "PR_HEAD": "${{ github.event.pull_request.head.sha }}"}
    assert merge["run"] == 'gh pr merge "$PR_NUMBER" --auto --squash --match-head-commit "$PR_HEAD"'
    assert jobs["label-major"]["env"] == target
    # The repository owns the label. A missing label must fail the only step.
    assert jobs["label-major"]["steps"] == [
        {
            "name": "Label major updates",
            "run": 'gh pr edit "$PR_NUMBER" --add-label needs-human',
        }
    ]
    assert not jobs["label-major"].get("continue-on-error")
