"""Compatibility contract for the extracted in-process job store."""

from p2l.jobs import job_store
from p2l.jobs import video_generator as video


def test_video_generator_shares_the_job_store_dictionary():
    assert video.jobs is job_store.jobs


def test_video_generator_keeps_legacy_job_state_helpers():
    assert video.update_job_status is job_store.update_job_status
    assert video._persist_job_manifest is job_store.persist_job_manifest
    assert video._restore_job_from_manifest is job_store.restore_job_from_manifest
    assert video._record_cache_result is job_store.record_cache_result


def test_private_runtime_values_are_removed_from_public_snapshots():
    snapshot = job_store.public_job_snapshot({
        "job_id": "architecture-test",
        "status": "queued",
        "_model_selection": object(),
        "_stage_started_at": 10.0,
    })

    assert snapshot == {"job_id": "architecture-test", "status": "queued"}
