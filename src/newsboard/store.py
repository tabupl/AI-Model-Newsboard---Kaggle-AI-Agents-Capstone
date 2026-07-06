"""Firestore access layer.

Design (architecture.md §4): the dataset is small (~10^3 docs), so the store
over-fetches and filters/sorts in Python instead of accumulating Firestore
composite indexes. Firestore's job here is durability across Cloud Run
scale-to-zero, not query power.

All writes validate through newsboard.schemas first — this module is the only
code that touches the Firestore SDK.
"""

from __future__ import annotations

from datetime import datetime, timezone

from google.cloud import firestore

from newsboard.config import Settings
from newsboard.normalize import ModelMatcher, doc_id_for
from newsboard.schemas import Benchmark, Digest, Mention, ModelDoc, Pricing, Score


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or Settings.from_env()
        self._client: firestore.Client | None = None

    @property
    def client(self) -> firestore.Client:
        # Lazy: building an MCP server (or importing tools in tests) must not
        # require Firestore credentials until a tool actually runs.
        if self._client is None:
            self._client = firestore.Client(
                project=self._settings.project, database=self._settings.database
            )
        return self._client

    # -- models ------------------------------------------------------------

    def upsert_model(self, model: ModelDoc) -> dict:
        """Create or merge a model doc.

        Merge rules keep ingestion idempotent and monotone: identity fields
        (first_seen) are preserved, incoming None never erases known data,
        aliases/source_ids accumulate, and scores/pricing are only written
        through their dedicated record_* paths.
        """
        ref = self.client.collection("models").document(doc_id_for(model.id))
        existing = ref.get()
        now = _now_iso()
        incoming = model.model_dump()

        if not existing.exists:
            incoming["first_seen"] = now
            incoming["last_updated"] = now
            ref.set(incoming)
            return {"id": model.id, "created": True}

        current = existing.to_dict()
        merged = dict(current)
        for key, value in incoming.items():
            if key in ("first_seen", "last_updated", "latest_scores", "current_pricing"):
                continue
            if key == "aliases":
                merged["aliases"] = sorted(set(current.get("aliases", [])) | set(value))
            elif key == "source_ids":
                merged_ids = dict(current.get("source_ids", {}))
                for sk, sv in value.items():
                    if sk == "arxiv":
                        merged_ids["arxiv"] = sorted(
                            set(merged_ids.get("arxiv", [])) | set(sv)
                        )
                    elif sv is not None:
                        merged_ids[sk] = sv
                merged["source_ids"] = merged_ids
            elif value is not None:
                merged[key] = value
        merged["last_updated"] = now
        ref.set(merged)
        return {"id": model.id, "created": False}

    def get_model(self, id_or_alias: str) -> dict | None:
        """Resolve by canonical slug first, then via the alias matcher."""
        doc = self.client.collection("models").document(doc_id_for(id_or_alias)).get()
        if doc.exists:
            return doc.to_dict()
        models = self.all_models()
        matcher = self.build_matcher(models)
        matched_id = matcher.match(id_or_alias)
        if matched_id is None:
            return None
        return next((m for m in models if m["id"] == matched_id), None)

    def all_models(self) -> list[dict]:
        return [doc.to_dict() for doc in self.client.collection("models").stream()]

    @staticmethod
    def build_matcher(models: list[dict]) -> ModelMatcher:
        """Ordered passes: canonical names claim keys first, then their
        marketing-stripped stems, then aliases, then alias stems — so a
        looser key can never shadow a more canonical one."""
        matcher = ModelMatcher()
        ordered = sorted(models, key=lambda m: m["id"])
        canonical = {
            m["id"]: [m["id"], m["id"].split("/", 1)[-1], m.get("display_name", "")]
            for m in ordered
        }
        for m in ordered:
            matcher.add(m["id"], canonical[m["id"]])
        for m in ordered:
            matcher.add_stripped(m["id"], canonical[m["id"]])
        for m in ordered:
            matcher.add(m["id"], m.get("aliases", []))
        for m in ordered:
            matcher.add_stripped(m["id"], m.get("aliases", []))
        return matcher

    # -- benchmarks ----------------------------------------------------------

    def put_benchmark(self, benchmark: Benchmark) -> None:
        self.client.collection("benchmarks").document(benchmark.id).set(
            benchmark.model_dump()
        )

    def list_benchmarks(self) -> list[dict]:
        return [d.to_dict() for d in self.client.collection("benchmarks").stream()]

    # -- scores / pricing ----------------------------------------------------

    def record_score(self, score: Score) -> dict:
        """Append to the score log and denormalize onto the model when the
        entry is at least as fresh as the current one (undated never beats
        dated). The log doc id is deterministic per (model, benchmark, date,
        source) so retried ingestion runs stay idempotent."""
        log_id = doc_id_for(
            f"{score.model_id}|{score.benchmark_id}|{score.date or 'undated'}|{score.source}"
        )
        self.client.collection("scores").document(log_id).set(score.model_dump())

        ref = self.client.collection("models").document(doc_id_for(score.model_id))
        snapshot = ref.get()
        if not snapshot.exists:
            return {"denormalized": False, "reason": "model not found"}
        latest = snapshot.to_dict().get("latest_scores", {})
        current = latest.get(score.benchmark_id)
        if current is None or (score.date or "") >= (current.get("date") or ""):
            latest[score.benchmark_id] = {
                "value": score.value,
                "date": score.date,
                "source_url": score.source_url,
            }
            ref.update({"latest_scores": latest, "last_updated": _now_iso()})
            return {"denormalized": True}
        return {"denormalized": False, "reason": "newer score already recorded"}

    def record_price(self, model_id: str, pricing: Pricing) -> None:
        """Write the dated history point and refresh current_pricing."""
        ref = self.client.collection("models").document(doc_id_for(model_id))
        ref.collection("price_history").document(pricing.as_of).set(
            pricing.model_dump()
        )
        ref.update({"current_pricing": pricing.model_dump(), "last_updated": _now_iso()})

    def get_price_history(self, model_id: str) -> list[dict]:
        ref = self.client.collection("models").document(doc_id_for(model_id))
        return sorted(
            (d.to_dict() for d in ref.collection("price_history").stream()),
            key=lambda p: p["as_of"],
        )

    # -- mentions / digests ----------------------------------------------------

    def record_mention(self, mention: Mention) -> None:
        # Deterministic doc id so re-ingesting the same thread/paper updates
        # in place instead of duplicating.
        key = doc_id_for(f"{mention.model_id}-{mention.kind}-{mention.url.split('/')[-1]}")
        self.client.collection("mentions").document(key).set(mention.model_dump())

    def get_mentions(self, model_id: str, limit: int = 20) -> list[dict]:
        query = self.client.collection("mentions").where(
            filter=firestore.FieldFilter("model_id", "==", model_id)
        )
        mentions = [d.to_dict() for d in query.stream()]
        mentions.sort(key=lambda m: (m.get("points") or 0), reverse=True)
        return mentions[:limit]

    def write_digest(self, digest: Digest) -> None:
        self.client.collection("digests").document(digest.date).set(digest.model_dump())

    def digests_since(self, since_date: str) -> list[dict]:
        digests = [d.to_dict() for d in self.client.collection("digests").stream()]
        return sorted(
            (d for d in digests if d["date"] >= since_date),
            key=lambda d: d["date"],
            reverse=True,
        )

    # -- observability -----------------------------------------------------

    def record_ingestion_run(self, run_id: str, payload: dict) -> None:
        self.client.collection("ingestion_runs").document(run_id).set(payload)
