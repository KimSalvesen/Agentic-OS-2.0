"""Implementation of the sole v0.1 domain skill: project.bootstrap.v1."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..errors import ExistingProjectError, WorkspaceBoundaryError
from ..util import NO_WINDOW_CREATIONFLAGS, hash_file, hash_json, is_within, safe_child, utc_now


CANONICAL_FILES: dict[str, str] = {
    "understanding-contract": "understanding-contract.json",
    "verified-facts": "verified-facts.json",
    "assumptions": "assumptions.json",
    "decisive-questions": "decisive-questions.json",
    "reversible-defaults": "reversible-defaults.json",
    "scope": "scope.json",
    "out-of-scope": "out-of-scope.json",
    "authority-map": "authority-map.json",
    "project-structure-proposal": "project-structure-proposal.json",
    "acceptance-criteria": "acceptance-criteria.json",
    "work-plan": "work-plan.json",
    "verification-plan": "verification-plan.json",
    "risk-register": "risk-register.json",
    "handoff": "handoff.json",
}


class ProjectBootstrapSkill:
    skill_id = "project.bootstrap.v1"
    skill_version = "1.0.0"
    package_name = "KIM-BOOTSTRAP"

    def __init__(self, source_repo: Path, state_root: Path):
        self.source_repo = source_repo.resolve(strict=False)
        self.state_root = state_root.resolve(strict=False)

    def validate_workspace(
        self,
        target: Path,
        *,
        allow_owned_resume: bool = False,
        existing_project: bool = False,
    ) -> Path:
        target = target.resolve(strict=False)
        if target == target.anchor or str(target) == target.anchor:
            raise WorkspaceBoundaryError("A filesystem root cannot be a project workspace")
        if is_within(self.source_repo, target):
            raise WorkspaceBoundaryError("Project workspace may not be inside the KIM OS source repository")
        if is_within(self.state_root, target) or is_within(target, self.state_root):
            raise WorkspaceBoundaryError("Project workspace and runtime state must remain separate")
        if not target.parent.exists() or not target.parent.is_dir():
            raise WorkspaceBoundaryError(
                "The parent directory must already exist; KIM OS will create only the selected project root"
            )
        if target.exists() and not target.is_dir():
            raise WorkspaceBoundaryError("The selected project workspace is not a directory")
        if existing_project:
            # Continue-on-existing: the folder must already hold a project, and
            # it must not already be KIM OS-managed (that is a resume, not an
            # onboarding). The bootstrap only ever adds KIM-BOOTSTRAP/.
            if not target.is_dir() or not any(target.iterdir()):
                raise WorkspaceBoundaryError(
                    "Fortsätt-på-existerande kräver en befintlig mapp med innehåll"
                )
            if (target / self.package_name).exists() and not allow_owned_resume:
                raise ExistingProjectError(
                    "Mappen är redan ett KIM OS-projekt (KIM-BOOTSTRAP finns). "
                    "Öppna det under Projekt i stället."
                )
            return target
        if target.exists() and any(target.iterdir()):
            if allow_owned_resume and self._looks_owned(target):
                return target
            raise ExistingProjectError(
                "Mappen innehåller redan filer. Välj 'Fortsätt på existerande "
                "projekt' för att arbeta vidare i den."
            )
        return target

    def workspace_inventory(self, target: Path, *, max_top_entries: int = 200) -> dict[str, Any]:
        """Bounded read-only inventory of an existing project for UNDERSTANDING.

        Top-level names, rough size, and a README excerpt — enough for the
        engine to ground the contract in what actually exists, without ever
        shipping the whole tree."""

        target = target.resolve(strict=False)
        top_level = []
        for item in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            top_level.append(
                {"name": item.name, "type": "dir" if item.is_dir() else "file"}
            )
            if len(top_level) >= max_top_entries:
                break
        file_count = 0
        ignored = {".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"}
        for root, dirnames, filenames in os.walk(target):
            dirnames[:] = [name for name in dirnames if name not in ignored]
            file_count += len(filenames)
            if file_count > 20000:
                break
        readme_excerpt = ""
        for candidate in ("README.md", "README.txt", "README.rst", "readme.md"):
            readme = target / candidate
            if readme.is_file():
                try:
                    readme_excerpt = readme.read_text(
                        encoding="utf-8", errors="replace"
                    )[:2000]
                except OSError:
                    readme_excerpt = ""
                break
        return {
            "top-level": top_level,
            "file-count": file_count,
            "readme-excerpt": readme_excerpt,
            "collected-at": utc_now(),
        }

    def _looks_owned(self, target: Path) -> bool:
        allowed = {self.package_name, ".git"}
        names = {item.name for item in target.iterdir()}
        return bool(names) and names <= allowed and (target / self.package_name).is_dir()

    @staticmethod
    def _wrap(
        *,
        output_id: str,
        content: Any,
        run: dict[str, Any],
        contract: dict[str, Any],
        producer: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "artifact-id": f"artifact-{output_id}",
            "artifact-version": "1.0.0",
            "output-id": output_id,
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "contract-revision-id": contract["contract-revision-id"],
            "producer": producer,
            "source-refs": [
                {"type": "intent", "id": run["intent-id"]},
                {
                    "type": "contract-revision",
                    "id": contract["contract-revision-id"],
                    "hash": contract["contract-hash"],
                },
            ],
            "content": content,
            "content-hash": hash_json(content),
            "mode": "EXPERIMENTAL",
        }

    def build_outputs(
        self, run: dict[str, Any], contract: dict[str, Any], approval: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        payload = contract["payload"]
        producer = {
            "adapter-id": run["understanding-producer"]["adapter-id"],
            "adapter-version": run["understanding-producer"]["adapter-version"],
            "engine-identity": run["understanding-producer"]["engine-identity"],
            "execution-component": "core.project-bootstrap.experimental.v1",
        }
        content: dict[str, Any] = {
            "understanding-contract": contract,
            "verified-facts": payload["verified_facts"],
            "assumptions": payload["assumptions"],
            "decisive-questions": payload["decisive_questions"],
            "reversible-defaults": payload["reversible_defaults"],
            "scope": payload["scope"],
            "out-of-scope": payload["out_of_scope"],
            "authority-map": {
                "mode": "EXPERIMENTAL",
                "formal-owner-signing": "NOT IMPLEMENTED",
                "persistent-governing-memory": "DISABLED",
                "experimental-owner-action": {
                    "action-id": approval["action-id"],
                    "action": approval["action"],
                    "actor-label": approval["actor-label"],
                    "subject": approval["subject"],
                    "exact-revision": approval["exact-revision"],
                    "exact-hash": approval["exact-hash"],
                },
                "notice": "Experimental approval — not cryptographically owner-signed",
                "future-gates-not-claimed": ["OOD-001", "GATE_UNDERSTANDING_APPROVAL"],
            },
            "project-structure-proposal": {
                "proposal-only": True,
                "entries": payload["project_structure"],
                "notice": "No proposed source structure was created by this bootstrap.",
            },
            "acceptance-criteria": payload["acceptance_criteria"],
            "work-plan": [
                {"step": 1, "action": "Review and accept the bootstrap package", "dependency": "EXPERIMENTAL owner action"},
                {"step": 2, "action": "Resolve open questions and assumptions", "dependency": "step 1"},
                {"step": 3, "action": "Create implementation-specific project files in a future authorized workflow", "dependency": "step 2"},
                {"step": 4, "action": "Verify implementation against acceptance criteria", "dependency": "step 3"},
            ],
            "verification-plan": {
                "requested-plan": payload["verification_plan"],
                "runtime-checks": [
                    "artifact existence",
                    "schema completeness",
                    "contract revision binding",
                    "workspace scope",
                    "acceptance traceability",
                    "forbidden file absence",
                    "artifact hash integrity",
                ],
                "independence-target": "Separate Codex context",
                "formal-level-2-claim": False,
            },
            "risk-register": payload["risks"],
            "handoff": {
                "goal": payload["goal"],
                "artifact-index": list(CANONICAL_FILES.values()),
                "open-items": [
                    question
                    for question in payload["decisive_questions"]
                    if question.get("blocking") is not True
                ],
                "known-disabled-features": [
                    "formal owner signing",
                    "persistent governing memory",
                    "existing-project workflow",
                    "remote and push",
                    "scheduling",
                    "high-risk automation",
                ],
            },
        }
        return {
            output_id: self._wrap(
                output_id=output_id,
                content=output_content,
                run=run,
                contract=contract,
                producer=producer,
            )
            for output_id, output_content in content.items()
        }

    def write_package(
        self,
        *,
        run: dict[str, Any],
        contract: dict[str, Any],
        approval: dict[str, Any],
        git_init: bool,
        allow_owned_resume: bool = False,
        existing_project: bool = False,
    ) -> dict[str, Any]:
        target = self.validate_workspace(
            Path(run["project-workspace"]),
            allow_owned_resume=allow_owned_resume,
            existing_project=existing_project,
        )
        outputs = self.build_outputs(run, contract, approval)

        package_dir = target / self.package_name
        resumable = target.exists() and (
            self._looks_owned(target) or (existing_project and package_dir.exists())
        )
        if resumable:
            expected = self._manifest_for_existing(package_dir)
            if expected is None:
                raise ExistingProjectError("Owned resume package is incomplete or has invalid hashes")
            if git_init and not (target / ".git").is_dir():
                self._git_init(target)
            return expected

        if not target.exists():
            target.mkdir()
        staging = safe_child(target, f".kim-bootstrap-staging-{run['run-id']}")
        staging.mkdir()
        artifact_records: list[dict[str, str]] = []
        for output_id, file_name in CANONICAL_FILES.items():
            path = safe_child(staging, file_name)
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                json.dump(outputs[output_id], handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            artifact_records.append(
                {
                    "artifact-id": outputs[output_id]["artifact-id"],
                    "output-id": output_id,
                    "relative-path": f"{self.package_name}/{file_name}",
                    "sha256": hash_file(path),
                    "content-hash": outputs[output_id]["content-hash"],
                }
            )
        manifest = {
            "manifest-version": "1.0.0",
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "workspace-root": str(target),
            "artifacts": artifact_records,
            "mode": "EXPERIMENTAL",
            "created-at": utc_now(),
        }
        manifest["manifest-hash"] = hash_json(manifest)
        manifest_path = safe_child(staging, "bootstrap-manifest.json")
        with manifest_path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, safe_child(target, self.package_name))

        if git_init:
            self._git_init(target)
        return manifest

    @staticmethod
    def _git_init(target: Path) -> None:
        git = shutil.which("git")
        if not git:
            raise RuntimeError("Git init was confirmed, but Git is unavailable")
        try:
            completed = subprocess.run(
                [git, "-C", str(target), "init"],
                text=True,
                encoding="utf-8",
                errors="strict",
                capture_output=True,
                timeout=30,
                check=False,
                creationflags=NO_WINDOW_CREATIONFLAGS,
            )
        except UnicodeError as exc:
            raise RuntimeError("git init returned output that was not valid UTF-8") from exc
        if completed.returncode != 0:
            raise RuntimeError(f"git init failed: {completed.stderr.strip()}")

    def _manifest_for_existing(self, package_dir: Path) -> dict[str, Any] | None:
        manifest_path = package_dir / "bootstrap-manifest.json"
        if not manifest_path.exists():
            return None
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            supplied = manifest.get("manifest-hash")
            material = {key: value for key, value in manifest.items() if key != "manifest-hash"}
            if supplied != hash_json(material):
                return None
            for artifact in manifest["artifacts"]:
                path = safe_child(package_dir.parent, artifact["relative-path"])
                if not path.is_file() or hash_file(path) != artifact["sha256"]:
                    return None
            return manifest
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return None
