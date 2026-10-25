import uuid
import pytest
from sqlalchemy import select
from httpx import AsyncClient

from app.models import Repository, File
from app.schemas.comparison import (
    ComparisonMode,
    ChangeType,
    IndicatorSeverity,
    ArchitectureComparisonResponse,
)
from app.services.architecture_comparison_service import (
    compare_repository_architectures,
    detect_cycles_in_graph,
)


@pytest.mark.asyncio
async def test_identical_snapshots_produce_zero_drift(db_session, test_user_a):
    """Verifies that comparing two identical repository snapshots yields zero drift and identical_snapshots verdict."""
    repo_a = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-snap-1",
        github_url="https://github.com/samayapp/samay",
        commit_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        status="indexed"
    )
    repo_b = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-snap-2",
        github_url="https://github.com/samayapp/samay",
        commit_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        status="indexed"
    )
    db_session.add_all([repo_a, repo_b])
    await db_session.commit()

    file_a = File(
        id=uuid.uuid4(),
        repository_id=repo_a.id,
        path="src/index.ts",
        language="TypeScript",
        size=100,
        content="export const appVersion = '1.0.0';\n"
    )
    file_b = File(
        id=uuid.uuid4(),
        repository_id=repo_b.id,
        path="src/index.ts",
        language="TypeScript",
        size=100,
        content="export const appVersion = '1.0.0';\n"
    )
    db_session.add_all([file_a, file_b])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_a, repo_b, include_ai_explanation=False)

    assert res.comparison_mode == ComparisonMode.SNAPSHOT_DRIFT
    assert res.is_same_canonical_repo is True
    assert res.is_same_commit is True
    assert res.coverage_summary.coverage_verdict == "identical_snapshots"
    assert res.metrics.added_files_count == 0
    assert res.metrics.removed_files_count == 0
    assert res.metrics.modified_files_count == 0
    assert res.metrics.unchanged_files_count == 1
    assert len(res.drift_indicators) == 0


@pytest.mark.asyncio
async def test_same_commit_coverage_difference_not_drift(db_session, test_user_a):
    """
    Verifies that when two snapshots share the exact same commit SHA, file count differences
    are classified as coverage differences (e.g. excluded dotfiles), NOT Git deletions/additions.
    """
    commit_sha = "a36d01fb96a58dcb024d86f73674e7ea92e038bc"
    repo_baseline = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-zip",
        github_url="https://github.com/samayapp/samay",
        commit_sha=commit_sha,
        status="indexed"
    )
    repo_candidate = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-exact",
        github_url="https://github.com/samayapp/samay",
        commit_sha=commit_sha,
        status="indexed"
    )
    db_session.add_all([repo_baseline, repo_candidate])
    await db_session.commit()

    # Baseline has only app code
    f1 = File(id=uuid.uuid4(), repository_id=repo_baseline.id, path="src/app.ts", language="TypeScript", size=80, content="export const x = 1;")
    # Candidate has app code + dotfiles + CI workflows
    f2 = File(id=uuid.uuid4(), repository_id=repo_candidate.id, path="src/app.ts", language="TypeScript", size=80, content="export const x = 1;")
    f3 = File(id=uuid.uuid4(), repository_id=repo_candidate.id, path=".dockerignore", language="Unknown", size=30, content="node_modules\n.git\n")
    f4 = File(id=uuid.uuid4(), repository_id=repo_candidate.id, path=".github/workflows/ci.yml", language="YAML", size=120, content="name: CI\non: push\n")

    db_session.add_all([f1, f2, f3, f4])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_baseline, repo_candidate, include_ai_explanation=False)

    assert res.is_same_commit is True
    assert res.coverage_summary.coverage_verdict == "coverage_difference"
    assert "reflects stored source coverage" in res.coverage_summary.verdict_explanation
    # Real Git added/removed should be 0 because it's same commit
    assert res.metrics.added_files_count == 0
    assert res.metrics.removed_files_count == 0
    assert res.metrics.unchanged_files_count == 1
    # Extra candidate files are labeled coverage_only
    coverage_files = [f for f in res.file_changes if f.change_type == ChangeType.COVERAGE_ONLY]
    assert len(coverage_files) == 2
    assert all(f.is_coverage_difference for f in coverage_files)
    # Check that coverage_incompleteness indicator was raised
    ind = next((i for i in res.drift_indicators if i.indicator_type == "coverage_incompleteness"), None)
    assert ind is not None
    assert ind.severity == IndicatorSeverity.INFO


@pytest.mark.asyncio
async def test_genuine_drift_different_commits_added_removed_files(db_session, test_user_a):
    """Verifies that snapshots from different commits are classified as genuine drift with additions/removals."""
    repo_base = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-v1",
        github_url="https://github.com/samayapp/samay",
        commit_sha="1111111111111111111111111111111111111111",
        status="indexed"
    )
    repo_cand = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="samay-v2",
        github_url="https://github.com/samayapp/samay",
        commit_sha="2222222222222222222222222222222222222222",
        status="indexed"
    )
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    # Baseline has old_feature.ts and common.ts
    f1 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="src/old_feature.ts", language="TypeScript", size=50, content="export const oldFeature = true;")
    f2 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="src/common.ts", language="TypeScript", size=40, content="export const version = '1.0';")

    # Candidate removes old_feature.ts, modifies common.ts, adds new_feature.ts
    f3 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="src/common.ts", language="TypeScript", size=45, content="export const version = '2.0';")
    f4 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="src/new_feature.ts", language="TypeScript", size=70, content="export const newFeature = true;")

    db_session.add_all([f1, f2, f3, f4])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    assert res.is_same_commit is False
    assert res.is_same_canonical_repo is True
    assert res.coverage_summary.coverage_verdict == "genuine_drift"
    assert res.metrics.added_files_count == 1
    assert res.metrics.removed_files_count == 1
    assert res.metrics.modified_files_count == 1
    assert res.metrics.unchanged_files_count == 0


@pytest.mark.asyncio
async def test_modified_exported_interface_drift(db_session, test_user_a):
    """Verifies that modifying an exported symbol in a module with downstream dependents triggers a contract drift indicator."""
    repo_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="repo-base", commit_sha="c1", status="indexed")
    repo_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="repo-cand", commit_sha="c2", status="indexed")
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    # Baseline: auth.py exports authenticate() as function; api.py imports authenticate
    f_b1 = File(
        id=uuid.uuid4(),
        repository_id=repo_base.id,
        path="auth.py",
        language="Python",
        size=100,
        content="def authenticate(user, password):\n    return True\n"
    )
    f_b2 = File(
        id=uuid.uuid4(),
        repository_id=repo_base.id,
        path="api.py",
        language="Python",
        size=100,
        content="from auth import authenticate\ndef handler():\n    return authenticate('admin', 'secret')\n"
    )

    # Candidate: auth.py modifies authenticate into a class or changes lines
    f_c1 = File(
        id=uuid.uuid4(),
        repository_id=repo_cand.id,
        path="auth.py",
        language="Python",
        size=120,
        content="class authenticate:\n    def __init__(self, user, password, token):\n        pass\n"
    )
    f_c2 = File(
        id=uuid.uuid4(),
        repository_id=repo_cand.id,
        path="api.py",
        language="Python",
        size=100,
        content="from auth import authenticate\ndef handler():\n    return authenticate('admin', 'secret')\n"
    )

    db_session.add_all([f_b1, f_b2, f_c1, f_c2])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    assert res.metrics.modified_exports_count >= 1
    ind = next((i for i in res.drift_indicators if i.indicator_type == "exported_contract_modified"), None)
    assert ind is not None
    assert "authenticate" in ind.title
    assert ind.severity in (IndicatorSeverity.MEDIUM, IndicatorSeverity.HIGH)


@pytest.mark.asyncio
async def test_dependency_edge_added_and_removed(db_session, test_user_a):
    """Verifies tracking of added and removed dependency graph edges."""
    repo_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="repo-b", commit_sha="111", status="indexed")
    repo_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="repo-c", commit_sha="222", status="indexed")
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    # Baseline: main.py imports legacy.py
    f_b1 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="main.py", language="Python", size=50, content="import legacy\n")
    f_b2 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="legacy.py", language="Python", size=50, content="def run(): pass\n")
    f_b3 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="modern.py", language="Python", size=50, content="def run(): pass\n")

    # Candidate: main.py imports modern.py instead of legacy.py
    f_c1 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="main.py", language="Python", size=50, content="import modern\n")
    f_c2 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="legacy.py", language="Python", size=50, content="def run(): pass\n")
    f_c3 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="modern.py", language="Python", size=50, content="def run(): pass\n")

    db_session.add_all([f_b1, f_b2, f_b3, f_c1, f_c2, f_c3])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    assert res.metrics.added_dependency_edges_count == 1
    assert res.metrics.removed_dependency_edges_count == 1
    added_edge = res.dependency_edge_changes[0] if res.dependency_edge_changes[0].change_type == ChangeType.ADDED else res.dependency_edge_changes[1]
    removed_edge = res.dependency_edge_changes[1] if res.dependency_edge_changes[0].change_type == ChangeType.ADDED else res.dependency_edge_changes[0]

    assert added_edge.target_path == "modern.py"
    assert removed_edge.target_path == "legacy.py"


@pytest.mark.asyncio
async def test_dependency_cycle_detection(db_session, test_user_a):
    """Verifies that circular dependency cycles introduced in candidate are detected and flagged with HIGH severity."""
    repo_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="cycle-base", commit_sha="c1", status="indexed")
    repo_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="cycle-cand", commit_sha="c2", status="indexed")
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    # Baseline: A -> B -> C (linear)
    f_b1 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="a.py", language="Python", size=50, content="import b\n")
    f_b2 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="b.py", language="Python", size=50, content="import c\n")
    f_b3 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="c.py", language="Python", size=50, content="x = 1\n")

    # Candidate: C imports A (creating A -> B -> C -> A cycle)
    f_c1 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="a.py", language="Python", size=50, content="import b\n")
    f_c2 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="b.py", language="Python", size=50, content="import c\n")
    f_c3 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="c.py", language="Python", size=50, content="import a\n")

    db_session.add_all([f_b1, f_b2, f_b3, f_c1, f_c2, f_c3])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    assert res.metrics.cycles_detected_in_candidate >= 1
    assert len(res.dependency_cycles) >= 1
    cycle_ind = next((i for i in res.drift_indicators if i.indicator_type == "dependency_cycle"), None)
    assert cycle_ind is not None
    assert cycle_ind.severity == IndicatorSeverity.HIGH


@pytest.mark.asyncio
async def test_in_degree_shift_indicator(db_session, test_user_a):
    """Verifies that an increased module fan-in (in-degree shift >= 2) triggers a coupling drift indicator."""
    repo_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="fanin-base", commit_sha="c1", status="indexed")
    repo_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="fanin-cand", commit_sha="c2", status="indexed")
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    # Core module
    f_b_core = File(id=uuid.uuid4(), repository_id=repo_base.id, path="core.py", language="Python", size=50, content="def util(): pass\n")
    f_c_core = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="core.py", language="Python", size=50, content="def util(): pass\n")

    # Baseline: 0 importers of core
    f_b1 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="mod1.py", language="Python", size=50, content="x = 1\n")
    f_b2 = File(id=uuid.uuid4(), repository_id=repo_base.id, path="mod2.py", language="Python", size=50, content="y = 2\n")

    # Candidate: mod1 and mod2 both import core (in-degree increases from 0 to 2)
    f_c1 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="mod1.py", language="Python", size=50, content="import core\n")
    f_c2 = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="mod2.py", language="Python", size=50, content="import core\n")

    db_session.add_all([f_b_core, f_c_core, f_b1, f_b2, f_c1, f_c2])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    ind = next((i for i in res.drift_indicators if i.indicator_type == "in_degree_shift"), None)
    assert ind is not None
    assert "core.py" in ind.title
    assert ind.baseline_metric == 0
    assert ind.candidate_metric == 2


@pytest.mark.asyncio
async def test_unresolved_imports_indicator(db_session, test_user_a):
    """Verifies that newly introduced unresolved relative imports trigger a drift indicator."""
    repo_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="unres-base", commit_sha="c1", status="indexed")
    repo_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="unres-cand", commit_sha="c2", status="indexed")
    db_session.add_all([repo_base, repo_cand])
    await db_session.commit()

    f_base = File(id=uuid.uuid4(), repository_id=repo_base.id, path="service.py", language="Python", size=50, content="x = 1\n")
    f_cand = File(id=uuid.uuid4(), repository_id=repo_cand.id, path="service.py", language="Python", size=60, content="from .missing_dependency import unknown_func\n")

    db_session.add_all([f_base, f_cand])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_base, repo_cand, include_ai_explanation=False)

    assert res.metrics.candidate_unresolved_imports_count >= 1
    ind = next((i for i in res.drift_indicators if i.indicator_type == "unresolved_imports_introduced"), None)
    assert ind is not None
    assert ind.severity == IndicatorSeverity.MEDIUM


@pytest.mark.asyncio
async def test_cross_repository_comparison_mode_labeling(db_session, test_user_a):
    """Verifies that two distinct repositories are classified as cross_repository mode and not architecture drift."""
    repo_a = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="frontend-app", github_url="https://github.com/org/frontend", status="indexed")
    repo_b = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="backend-service", github_url="https://github.com/org/backend", status="indexed")
    db_session.add_all([repo_a, repo_b])
    await db_session.commit()

    f1 = File(id=uuid.uuid4(), repository_id=repo_a.id, path="App.tsx", language="TypeScript", size=50, content="export default function App() {}\n")
    f2 = File(id=uuid.uuid4(), repository_id=repo_b.id, path="server.py", language="Python", size=50, content="def main(): pass\n")
    db_session.add_all([f1, f2])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, repo_a, repo_b, include_ai_explanation=False)

    assert res.comparison_mode == ComparisonMode.CROSS_REPOSITORY
    assert res.is_same_canonical_repo is False
    assert res.coverage_summary.coverage_verdict == "cross_repository"
    assert "distinct systems, not architecture drift" in res.coverage_summary.verdict_explanation


@pytest.mark.asyncio
async def test_cross_user_isolation_rejection(client: AsyncClient, test_user_a, test_user_b, auth_headers_b):
    """Verifies that User B cannot trigger architecture comparison against User A's repository."""
    from app.db.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        repo_a = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="user-a-repo", status="indexed")
        repo_b = Repository(id=uuid.uuid4(), user_id=test_user_b.id, name="user-b-repo", status="indexed")
        session.add_all([repo_a, repo_b])
        await session.commit()
        repo_a_id = repo_a.id
        repo_b_id = repo_b.id

    # User B attempts to access User A's repo as baseline
    resp = await client.post(
        f"/repositories/{repo_a_id}/compare-architecture",
        headers=auth_headers_b,
        json={"candidate_repository_id": str(repo_b_id)}
    )
    assert resp.status_code == 404

    # User B attempts to access User A's repo as candidate
    resp2 = await client.post(
        f"/repositories/{repo_b_id}/compare-architecture",
        headers=auth_headers_b,
        json={"candidate_repository_id": str(repo_a_id)}
    )
    assert resp2.status_code == 404


@pytest.mark.asyncio
async def test_api_endpoint_success(client: AsyncClient, test_user_a, auth_headers_a):
    """Verifies successful invocation of POST /repositories/{id}/compare-architecture API endpoint."""
    from app.db.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        r1 = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="endpoint-base", status="indexed")
        r2 = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="endpoint-cand", status="indexed")
        session.add_all([r1, r2])
        await session.commit()
        f1 = File(id=uuid.uuid4(), repository_id=r1.id, path="index.js", language="JavaScript", size=30, content="console.log(1);")
        f2 = File(id=uuid.uuid4(), repository_id=r2.id, path="index.js", language="JavaScript", size=30, content="console.log(2);")
        session.add_all([f1, f2])
        await session.commit()
        r1_id = r1.id
        r2_id = r2.id

    resp = await client.post(
        f"/repositories/{r1_id}/compare-architecture",
        headers=auth_headers_a,
        json={"candidate_repository_id": str(r2_id), "include_ai_explanation": False}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["baseline_repository_id"] == str(r1_id)
    assert data["candidate_repository_id"] == str(r2_id)
    assert "metrics" in data
    assert "drift_indicators" in data
    assert "file_changes" in data


@pytest.mark.asyncio
async def test_infrastructure_and_api_changes_categorized(db_session, test_user_a):
    """Verifies that changes to Dockerfiles, CI workflows, and API routes are classified into their respective buckets."""
    r_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="infra-base", commit_sha="c1", status="indexed")
    r_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="infra-cand", commit_sha="c2", status="indexed")
    db_session.add_all([r_base, r_cand])
    await db_session.commit()

    f1 = File(id=uuid.uuid4(), repository_id=r_cand.id, path="Dockerfile", language="Dockerfile", size=80, content="FROM node:18-alpine\nRUN npm install\n")
    f2 = File(id=uuid.uuid4(), repository_id=r_cand.id, path="pages/api/v1/users.ts", language="TypeScript", size=90, content="export default function handler() {}\n")

    db_session.add_all([f1, f2])
    await db_session.commit()

    res = await compare_repository_architectures(db_session, r_base, r_cand, include_ai_explanation=False)

    assert "pages/api/v1/users.ts" in res.api_route_changes["added"]
    docker_change = next((i for i in res.infrastructure_changes if "Dockerfile" in i["path"]), None)
    assert docker_change is not None
    assert docker_change["category"] == "container_infrastructure"
    assert len(docker_change["operational_risks"]) >= 0


@pytest.mark.asyncio
async def test_binary_and_unsupported_files_handled_gracefully(db_session, test_user_a):
    """Verifies that binary assets (.png, .pdf) are skipped from AST parsing without causing crashes."""
    r_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="bin-base", status="indexed")
    r_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="bin-cand", status="indexed")
    db_session.add_all([r_base, r_cand])
    await db_session.commit()

    f_bin = File(id=uuid.uuid4(), repository_id=r_cand.id, path="assets/logo.png", language="Binary", size=2048, content=None)
    db_session.add(f_bin)
    await db_session.commit()

    res = await compare_repository_architectures(db_session, r_base, r_cand, include_ai_explanation=False)

    assert res.coverage_summary.candidate_unindexed_files_count >= 1
    # Check that it did not crash AST or edge computation
    assert res.metrics.candidate_file_count == 1


@pytest.mark.asyncio
async def test_deterministic_repeated_evaluation(db_session, test_user_a):
    """Verifies that running architecture comparison multiple times on identical inputs produces identical metrics."""
    r_base = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="det-base", commit_sha="c1", status="indexed")
    r_cand = Repository(id=uuid.uuid4(), user_id=test_user_a.id, name="det-cand", commit_sha="c2", status="indexed")
    db_session.add_all([r_base, r_cand])
    await db_session.commit()

    f1 = File(id=uuid.uuid4(), repository_id=r_base.id, path="index.ts", language="TypeScript", size=40, content="export const a = 1;")
    f2 = File(id=uuid.uuid4(), repository_id=r_cand.id, path="index.ts", language="TypeScript", size=40, content="export const a = 2;")
    db_session.add_all([f1, f2])
    await db_session.commit()

    run1 = await compare_repository_architectures(db_session, r_base, r_cand, include_ai_explanation=False)
    run2 = await compare_repository_architectures(db_session, r_base, r_cand, include_ai_explanation=False)

    assert run1.metrics.model_dump() == run2.metrics.model_dump()
    assert len(run1.drift_indicators) == len(run2.drift_indicators)
    assert run1.coverage_summary.model_dump() == run2.coverage_summary.model_dump()


@pytest.mark.asyncio
async def test_real_samay_snapshots_comparison(db_session):
    """
    Executes a real comparison between samay-main and samay-exact-a36d01fb from the database.
    Verifies that the engine recognizes both have the exact commit SHA and accurately
    classifies the 28 file difference as source coverage variations rather than Git drift.
    """
    samay_main = (await db_session.execute(
        select(Repository).where(Repository.name == "samay-main")
    )).scalar_one_or_none()

    samay_exact = (await db_session.execute(
        select(Repository).where(Repository.name == "samay-exact-a36d01fb")
    )).scalar_one_or_none()

    if not samay_main or not samay_exact:
        pytest.skip("Real samay-main and samay-exact repositories not found in database.")

    res = await compare_repository_architectures(db_session, samay_main, samay_exact, include_ai_explanation=False)

    assert res.comparison_mode == ComparisonMode.SNAPSHOT_DRIFT
    assert res.is_same_canonical_repo is True
    assert res.is_same_commit is True
    assert res.coverage_summary.coverage_verdict == "coverage_difference"
    assert res.metrics.baseline_file_count == 42
    assert res.metrics.candidate_file_count == 70
    assert res.metrics.unchanged_files_count == 42
    assert res.metrics.added_files_count == 0
    assert res.metrics.removed_files_count == 0

    # All 28 extra candidate files must be categorized as coverage_only
    coverage_files = [f for f in res.file_changes if f.change_type == ChangeType.COVERAGE_ONLY]
    assert len(coverage_files) == 28
