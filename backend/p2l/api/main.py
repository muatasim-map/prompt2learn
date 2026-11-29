from flask import Flask, Response, g, request, jsonify, send_from_directory
from flask_cors import CORS
import hmac
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

# Allow `python p2l/api/main.py`: put the backend root on the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from p2l.core.console_io import configure_utf8_stdio

# Configure streams before importing the render pipeline. A Unicode diagnostic
# must never terminate a background worker on Windows' legacy console encoding.
configure_utf8_stdio()

from p2l.core.app_build import BUILD_ID, build_info, compute_build_id
from p2l.jobs.video_generator import generation_is_active, start_video_generation, get_job_status
from p2l.jobs.job_store import estimate_remaining_seconds
from p2l.api.runtime_checks import check_runtime_readiness
from p2l.core.learning_profiles import (
    normalize_curriculum_profile,
    normalize_explanation_mode,
)
from p2l.core.language_config import normalize_language
from p2l.jobs.job_history import cleanup_old_jobs, list_jobs
from p2l.llm.config import (
    DEFAULT_DURATION_SECONDS,
    DEFAULT_MODEL,
    HYBRID_UI_VALUE,
    MAX_TOPIC_CHARS,
    ProviderUnavailableError,
    UnknownModelError,
    hybrid_value,
    resolve_model_selection,
    supported_model_values,
)

# Get absolute path to frontend directory
from p2l.core.app_build import FRONTEND_DIR  # frontend/dist (npm run build)

app = Flask(__name__, 
            static_folder=str(FRONTEND_DIR),
            static_url_path='/static')
CORS(app)

# Ensure media directory exists (at project root level)
from p2l.media.media_paths import MEDIA_DIR
os.makedirs(MEDIA_DIR, exist_ok=True)
generation_admission = threading.Lock()
update_ready = threading.Event()


def _error_response(message, status_code, category, **details):
    payload = {
        'error': message,
        'error_category': category,
        'retryable': status_code >= 500,
    }
    if details:
        payload['details'] = details
    return jsonify(payload), status_code


def _client_ip() -> str:
    return request.remote_addr or "unknown"


_generate_hits: dict = {}


@app.before_request
def guard_api():
    """Optional protection for a deployed server (both off for localhost).

    ``P2L_ACCESS_TOKEN``: POST routes need ``Authorization: Bearer <token>`` or
    ``X-P2L-Token``. ``P2L_GENERATE_PER_HOUR``: per-IP cap on new lessons.
    """
    if request.method != "POST" or not request.path.startswith("/api/"):
        return None
    token = os.environ.get("P2L_ACCESS_TOKEN", "").strip()
    if token:
        sent = request.headers.get("X-P2L-Token") or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(sent.encode(), token.encode()):
            return _error_response("Access token required", 401, "unauthorized")
    if request.path == "/api/generate":
        limit = int(os.environ.get("P2L_GENERATE_PER_HOUR", "0") or 0)
        if limit > 0:
            now = time.time()
            hits = [t for t in _generate_hits.get(_client_ip(), []) if now - t < 3600]
            if len(hits) >= limit:
                return _error_response(f"Limit of {limit} lessons per hour reached", 429, "rate_limited")
            hits.append(now)
            _generate_hits[_client_ip()] = hits
    return None


@app.before_request
def admit_generation():
    if not app.config.get("RESTART_WHEN_IDLE") or request.method != "POST":
        return
    if request.endpoint not in {"generate_video", "continue_video", "retry_video", "retry_scene_video"}:
        return
    generation_admission.acquire()
    g.generation_admitted = True
    if update_ready.is_set() or compute_build_id() != BUILD_ID:
        return _error_response(
            "Update ready. The server restarts after active generation finishes. Try again shortly.",
            503, "update_ready",
        )


@app.teardown_request
def release_generation_admission(_error):
    if g.pop("generation_admitted", False):
        generation_admission.release()


@app.route('/')
def index():
    """Serve HTML that pins its browser assets to the running build."""
    from p2l.core.app_build import BUILD_ID

    index_file = FRONTEND_DIR / 'index.html'
    if not index_file.exists():
        return Response(
            'The Studio has not been built yet. Run `npm install && npm run build` '
            'in the frontend/ folder, then reload this page. The API is available.',
            status=503, mimetype='text/plain',
        )
    page = index_file.read_text(encoding='utf-8')
    response = Response(
        page.replace('__P2L_BUILD__', BUILD_ID),
        mimetype='text/html',
    )
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    return response


@app.route('/api/generate', methods=['POST'])
def generate_video():
    """Start video generation"""
    try:
        data = request.get_json(silent=True) or {}
        
        topic = data.get('topic')
        if not isinstance(topic, str) or not topic.strip():
            return _error_response('Topic is required', 400, 'invalid_request',
                                   field='topic')
        if len(topic.strip()) > MAX_TOPIC_CHARS:
            return _error_response(
                f'Topic must be {MAX_TOPIC_CHARS} characters or fewer',
                400,
                'invalid_request',
                field='topic',
                max_length=MAX_TOPIC_CHARS,
            )

        readiness = check_runtime_readiness()
        if not readiness['ready']:
            return _error_response(
                'Generation dependencies are not ready. Check /api/health for details.',
                503,
                'environment_not_ready',
                failed_checks=readiness['failed_checks'],
            )

        if not app.config.get("RESTART_WHEN_IDLE") and (info := build_info())['stale']:
            return _error_response(
                (
                    'Server is running OUTDATED code (source changed since startup). '
                    'Stop this server and run "python run.py" again, then retry. '
                    f"running_build={info['build_id']}"
                ),
                503,
                'stale_server',
                build=info,
            )

        llm_provider = str(data.get('llm_provider') or DEFAULT_MODEL).strip().lower()
        if llm_provider == HYBRID_UI_VALUE:
            llm_provider = hybrid_value(
                str(data.get('story_model') or '').strip().lower(),
                str(data.get('coder_model') or '').strip().lower(),
            )
        try:
            resolve_model_selection(llm_provider)
        except UnknownModelError as exc:
            return _error_response(str(exc), 400, 'invalid_request', field='llm_provider',
                                   supported=supported_model_values())
        except ProviderUnavailableError as exc:
            return _error_response(str(exc), 503, 'unavailable_model', field='llm_provider')
        enable_tts = data.get('enable_tts', True)
        tts_provider = data.get('tts_provider')
        tts_voice = data.get('tts_voice')
        tts_rate = data.get('tts_rate')
        bypass_cache = data.get('bypass_cache', True)
        bypass_scene_cache = data.get('bypass_scene_cache', True)
        target_duration = data.get('target_duration', DEFAULT_DURATION_SECONDS)
        language = normalize_language(data.get('language'))

        try:
            explanation_mode = normalize_explanation_mode(
                data.get('explanation_mode', 'general')
            )
            curriculum_profile = normalize_curriculum_profile(
                data.get('curriculum_profile', 'general')
            )
        except ValueError as exc:
            return _error_response(str(exc), 400, 'invalid_request',
                                   field='explanation_mode_or_curriculum_profile')
        
        # Start video generation
        job_id = start_video_generation(
            topic,
            enable_tts,
            llm_provider,
            tts_provider,
            tts_voice,
            tts_rate,
            bypass_cache,
            bypass_scene_cache,
            target_duration,
            explanation_mode,
            curriculum_profile,
            language,
        )
        return jsonify({
            'job_id': job_id,
            'status': 'queued',
            'message': 'Video generation started',
            'explanation_mode': explanation_mode,
            'curriculum_profile': curriculum_profile,
            'language': language,
        }), 202
        
    except Exception as e:
        return _error_response(str(e), 500, 'internal_error')

@app.route('/api/generate/continue', methods=['POST'])
def continue_video():
    """Continue video generation with revised script"""
    try:
        data = request.get_json(silent=True) or {}
        job_id = data.get('job_id')
        video_data = data.get('video_data')
        
        if not job_id:
            return _error_response('Job ID is required', 400, 'invalid_request',
                                   field='job_id')
        if not video_data:
            return _error_response('Video data is required', 400, 'invalid_request',
                                   field='video_data')
            
        from p2l.jobs.video_generator import continue_video_generation as resume_gen
        
        success = resume_gen(job_id, video_data)
        if success:
            return jsonify({
                'job_id': job_id,
                'status': 'queued',
                'message': 'Video generation resumed'
            }), 200
        else:
            return _error_response('Job not found or invalid status', 409,
                                   'invalid_job_state', job_id=job_id)
            
    except Exception as e:
        return _error_response(str(e), 500, 'internal_error')


@app.route('/api/generate/cancel', methods=['POST'])
def cancel_video():
    """Cancel a queued, running or awaiting-review job."""
    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    if not job_id:
        return _error_response('job_id is required', 400, 'invalid_request')
    from p2l.jobs.video_generator import cancel_job

    outcome = cancel_job(job_id)
    if outcome == 'not_found':
        return _error_response('Job not found', 404, 'job_not_found', job_id=job_id)
    if outcome == 'not_cancellable':
        return _error_response('Only a queued, running or awaiting-review job can be cancelled',
                               409, 'invalid_job_state', job_id=job_id)
    return jsonify({'job_id': job_id, 'status': outcome}), 200


@app.route('/api/generate/retry', methods=['POST'])
def retry_video():
    """Retry a failed job, reusing every successful cached artifact."""
    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    if not job_id:
        return _error_response('Job ID is required', 400, 'invalid_request',
                               field='job_id')

    from p2l.jobs.video_generator import retry_failed_generation

    if not retry_failed_generation(job_id):
        return _error_response(
            'Job not found, has no reviewed script, or is not in failed state.',
            409,
            'invalid_job_state',
            job_id=job_id,
        )
    return jsonify({
        'job_id': job_id,
        'status': 'queued',
        'message': 'Recovery started; successful cached artifacts will be reused.',
    }), 202


@app.route('/api/generate/retry-scene', methods=['POST'])
def retry_scene_video():
    """Retry or replace one failed/flagged scene while reusing its siblings."""
    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    scene_index = data.get('scene_index')
    if not job_id or scene_index is None:
        return _error_response(
            'Job ID and scene index are required',
            400,
            'invalid_request',
            fields=['job_id', 'scene_index'],
        )
    try:
        scene_index = int(scene_index)
    except (TypeError, ValueError):
        return _error_response('Scene index must be an integer', 400, 'invalid_request')

    from p2l.jobs.video_generator import retry_scene_generation

    if not retry_scene_generation(
        job_id,
        scene_index,
        visual_direction=data.get('visual_direction'),
    ):
        return _error_response(
            'Scene is not eligible for scoped recovery or another retry is active.',
            409,
            'invalid_scene_retry_state',
            job_id=job_id,
            scene_index=scene_index,
        )
    return jsonify({
        'job_id': job_id,
        'scene_index': scene_index,
        'status': 'queued',
        'message': 'Scene recovery started; successful sibling scenes will be reused.',
    }), 202


@app.route('/api/jobs', methods=['GET'])
def list_past_jobs():
    """Recent lessons (newest first) from the saved job records."""
    try:
        limit = int(request.args.get('limit', 20))
    except ValueError:
        limit = 20
    return jsonify({'jobs': list_jobs(limit)})


@app.route('/api/progress/<job_id>', methods=['GET'])
def get_progress(job_id):
    """Get video generation progress"""
    job = get_job_status(job_id)

    if not job:
        return _error_response('Job not found', 404, 'not_found', job_id=job_id)

    # The activity feed is append-only server-side; a client passes the highest
    # seq it has already rendered so each poll returns only what is new. Without
    # ?since= the whole (bounded) backlog comes back, which is what a page
    # reload or a late-joining client needs.
    payload = dict(job)
    payload["update_ready"] = update_ready.is_set()
    if payload.get("stage_started_at"):
        try:
            stage_started = datetime.fromisoformat(payload["stage_started_at"]).timestamp()
            payload["stage_elapsed_seconds"] = round(max(0.0, time.time() - stage_started), 2)
        except (TypeError, ValueError, OSError):
            pass
    payload["estimated_remaining_seconds"] = estimate_remaining_seconds(payload)
    feed = payload.get('messages') or []
    since = request.args.get('since', type=int)
    if since is not None:
        feed = [m for m in feed if m.get('seq', 0) > since]
    payload['messages'] = feed
    payload['message_seq'] = job.get('message_seq', 0)

    return jsonify(payload)


@app.route('/media/<path:filename>')
def serve_media(filename):
    """Serve generated media files"""
    return send_from_directory(MEDIA_DIR, filename)


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint.

    Includes the build fingerprint of the code this process is actually running.
    The local launcher applies pending updates once generation is idle.
    """
    from p2l.core.app_build import build_info
    readiness = check_runtime_readiness()
    return jsonify({
        'status': 'healthy' if readiness['ready'] else 'degraded',
        'service': 'Prompt2Learn.ai API',
        'build': build_info(),
        'update_ready': update_ready.is_set(),
        'readiness': readiness,
    })


def restart_when_idle(server):
    while True:
        time.sleep(1)
        with generation_admission:
            if compute_build_id() == BUILD_ID:
                update_ready.clear()
                continue
            if not update_ready.is_set():
                print("Update ready. Waiting for active generation to finish.", flush=True)
                update_ready.set()
            if generation_is_active():
                continue
        # Admission stays closed through shutdown. Release the lock so a
        # request already waiting on it can receive the update response.
        server.shutdown()
        return


def main(*, managed=False):
    """Start the local Flask development server."""
    port = int(os.getenv("PORT", 5000))
    print("=" * 80)
    print("Prompt2Learn.ai Server")
    print("=" * 80)
    print("Starting Flask server...")
    print(f"Access the web interface at: http://localhost:{port}")
    print("=" * 80)
    from p2l.core.app_build import BUILD_ID
    print(f"Build: {BUILD_ID}   (also shown at /api/health)")
    readiness = check_runtime_readiness()
    if readiness["ready"]:
        print("Readiness: all required generation dependencies are available")
    else:
        print(f"Readiness: missing {', '.join(readiness['failed_checks'])}")
    removed = cleanup_old_jobs()
    if removed:
        print(f"Retention: removed {removed} old job folder(s) (P2L_MEDIA_RETENTION_DAYS)")
    if managed:
        from werkzeug.serving import make_server

        app.config["RESTART_WHEN_IDLE"] = True
        server = make_server("0.0.0.0", port, app, threaded=True)
        print("Source changes restart the server when generation is idle.", flush=True)
        threading.Thread(target=restart_when_idle, args=(server,), daemon=True).start()
        server.serve_forever()
        return 75 if update_ready.is_set() else 0

    print("\nNOTE: Run python run.py to enable automatic idle restarts.")
    print("      Restart the server manually if you make code changes.")
    print("      If /api/health reports \"stale\": true, this process is running OLD code.\n")
    
    app.run(
        host='0.0.0.0',
        port=port,
        debug=True,
        use_reloader=False,  # Disable auto-reload to prevent losing job state
        threaded=True
    )


if __name__ == '__main__':
    sys.exit(main(managed="--restart-when-idle" in sys.argv))
