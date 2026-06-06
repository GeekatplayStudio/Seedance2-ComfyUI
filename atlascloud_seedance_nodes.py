import json
import os
import shutil
import subprocess
import time
from urllib.parse import urlparse
from typing import Any, Dict, Optional, Tuple

import requests

try:
    import folder_paths  # type: ignore
except Exception:
    folder_paths = None


DEFAULT_BASE_URL = "https://api.atlascloud.ai"
BRAND_CATEGORY = "Geekatplay Studio/AtlasCloud Seedance"


class AtlasCloudApiError(Exception):
    pass


def _normalize_base_url(base_url: str) -> str:
    base = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not base.startswith("http://") and not base.startswith("https://"):
        base = f"https://{base}"
    return base


def _auth_headers(api_key: str, content_type: bool = True) -> Dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"}
    if content_type:
        headers["Content-Type"] = "application/json"
    return headers


def _safe_json(response: requests.Response) -> Dict[str, Any]:
    try:
        return response.json()
    except Exception as exc:
        text = (response.text or "").strip()
        text_snippet = text[:1000] if text else "<empty response body>"
        # Many gateway/proxy failures return HTML, not JSON.
        if response.status_code >= 400:
            return {
                "message": f"HTTP {response.status_code} non-JSON response: {text_snippet}",
                "raw_body": text_snippet,
            }

        raise AtlasCloudApiError(
            f"Failed to parse JSON response (status={response.status_code}): {text_snippet}"
        ) from exc

def _extract_error_text(data: Dict[str, Any]) -> str:
    if not isinstance(data, dict):
        return "Unknown API error"

    for key in ("message", "error", "detail"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    payload = data.get("data")
    if isinstance(payload, dict):
        for key in ("message", "error", "detail"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()

    # Fall back to numeric/string codes if present.
    for key in ("code", "status", "error_code"):
        value = data.get(key)
        if isinstance(value, (int, float)):
            return f"API returned code {int(value)}"
        if isinstance(value, str) and value.strip():
            return value.strip()

    if isinstance(payload, dict):
        for key in ("code", "status", "error_code"):
            value = payload.get(key)
            if isinstance(value, (int, float)):
                return f"API returned code {int(value)}"
            if isinstance(value, str) and value.strip():
                return value.strip()

    try:
        raw = json.dumps(data, ensure_ascii=True)
        if raw and raw != "{}":
            return raw[:500]
    except Exception:
        pass

    return "Unknown API error"


def _raise_for_http_error(response: requests.Response, data: Dict[str, Any], stage: str) -> None:
    if response.status_code < 400:
        return

    message = _extract_error_text(data)
    lower = message.lower()

    if "output audio may contain sensitive information" in lower:
        raise AtlasCloudApiError(
            f"{stage} blocked by content safety: generated audio may contain sensitive information. "
            f"Set generate_audio=false in AtlasCloud - Seedance Params and retry. Details: {message}"
        )

    if "copyright restriction" in lower or "copyright restrictions" in lower:
        raise AtlasCloudApiError(
            f"{stage} blocked by copyright policy. Rephrase prompt to avoid copyrighted characters, titles, logos,"
            f" or trademarked visual styles and retry. Details: {message}"
        )

    if response.status_code in (401, 403) or "api key" in lower or "unauthorized" in lower:
        raise AtlasCloudApiError(
            f"{stage} failed: invalid API key or unauthorized access. Details: {message}"
        )

    if response.status_code in (402, 429) or "insufficient" in lower or "credit" in lower or "balance" in lower:
        raise AtlasCloudApiError(
            f"{stage} failed: insufficient credits/balance or rate limit reached. Details: {message}"
        )

    raise AtlasCloudApiError(
        f"{stage} failed (status={response.status_code}). Details: {message}"
    )


def _extract_prediction_id(data: Dict[str, Any]) -> Optional[str]:
    payload = data.get("data", data)
    prediction_id = payload.get("id") if isinstance(payload, dict) else None
    if prediction_id:
        return str(prediction_id)
    return None


def _parse_json_object(input_text: str, field_name: str) -> Dict[str, Any]:
    raw = (input_text or "").strip()
    if not raw:
        return {}

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AtlasCloudApiError(f"{field_name} must be valid JSON.") from exc

    if not isinstance(parsed, dict):
        raise AtlasCloudApiError(f"{field_name} must be a JSON object.")

    return parsed


def _available_input_files() -> list:
    if folder_paths is None:
        return []

    input_dir = folder_paths.get_input_directory()
    allowed_ext = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".mp4", ".mov", ".webm", ".mkv", ".avi"}
    files = []
    for name in os.listdir(input_dir):
        path = os.path.join(input_dir, name)
        if os.path.isfile(path) and os.path.splitext(name.lower())[1] in allowed_ext:
            files.append(name)
    files.sort()
    return files


def _resolve_api_key(input_api_key: str) -> str:
    key = (input_api_key or "").strip()
    if key and (
        key.upper().startswith("PASTE_YOUR_")
        or key.lower().startswith("your-api-key")
        or key.lower() in {"api_key", "apikey", "changeme"}
    ):
        raise AtlasCloudApiError(
            "API key is a placeholder value. Replace it with a real AtlasCloud key or leave empty to use ATLASCLOUD_API_KEY env var."
        )

    if key:
        return key

    env_key = (os.getenv("ATLASCLOUD_API_KEY") or "").strip()
    if env_key:
        return env_key

    raise AtlasCloudApiError(
        "API key is empty. Set it in the node or configure ATLASCLOUD_API_KEY environment variable."
    )


def _guess_ext_from_url(url: str) -> str:
    path = urlparse(url).path or ""
    ext = os.path.splitext(path)[1].lower()
    if ext in {".mp4", ".mov", ".webm", ".mkv", ".avi"}:
        return ext
    return ".mp4"


def _download_file(url: str, target_path: str, timeout_seconds: int = 300) -> str:
    response = requests.get(url, stream=True, timeout=timeout_seconds)
    if response.status_code >= 400:
        raise AtlasCloudApiError(
            f"Download failed (status={response.status_code}): {response.text}"
        )

    with open(target_path, "wb") as output_file:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                output_file.write(chunk)

    return target_path


def _convert_video_with_ffmpeg(source_path: str, target_path: str) -> Optional[str]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        source_path,
        target_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise AtlasCloudApiError(
            f"ffmpeg conversion failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return target_path


def _save_result_video(
    result_url: str,
    subfolder: str,
    filename_prefix: str,
    output_format: str,
) -> Tuple[str, str]:
    if folder_paths is not None:
        output_root = folder_paths.get_output_directory()
    else:
        output_root = os.path.join(os.getcwd(), "output")

    target_dir = os.path.join(output_root, (subfolder or "atlascloud").strip() or "atlascloud")
    os.makedirs(target_dir, exist_ok=True)

    source_ext = _guess_ext_from_url(result_url)
    stem = (filename_prefix or "atlascloud_seedance").strip() or "atlascloud_seedance"
    ts = int(time.time())
    download_path = os.path.join(target_dir, f"{stem}_{ts}{source_ext}")
    _download_file(result_url, download_path)

    desired_format = (output_format or "source").lower()
    if desired_format == "source":
        return download_path, "saved"

    desired_ext = f".{desired_format}"
    if desired_ext == source_ext:
        return download_path, "saved"

    converted_path = os.path.join(target_dir, f"{stem}_{ts}{desired_ext}")
    converted = _convert_video_with_ffmpeg(download_path, converted_path)
    if converted is None:
        return download_path, "saved_without_conversion_ffmpeg_not_found"

    return converted, "saved_and_converted"


def _result_endpoint_fetch(api_config: Dict[str, Any], prediction_id: str) -> Dict[str, Any]:
    api_key = api_config["api_key"]
    timeout_seconds = int(api_config["timeout_seconds"])
    base_url = api_config["base_url"]

    endpoint = f"{base_url}/api/v1/model/result/{prediction_id}"
    response = requests.get(
        endpoint,
        headers=_auth_headers(api_key),
        timeout=timeout_seconds,
    )
    data = _safe_json(response)
    _raise_for_http_error(response, data, "Result retrieval")

    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        return data["data"]
    return data if isinstance(data, dict) else {}


def _is_i2v_model(model: str) -> bool:
    m = (model or "").lower()
    return (
        "image-to-video" in m
        or "i2v" in m
        or "start-end" in m
        or "flf2v" in m
    )


def _is_param_rejection(data: Dict[str, Any]) -> bool:
    message = _extract_error_text(data).lower()
    return (
        "invalid parameter" in message
        or "not supported" in message
        or "unknown field" in message
        or "unexpected" in message
    )


def _add_i2v_compat_aliases(payload: Dict[str, Any], image_url: str, last_image_url: str) -> Dict[str, Any]:
    enriched = dict(payload)

    if image_url:
        enriched.setdefault("image", image_url)
        enriched.setdefault("image_urls", [image_url])
        enriched.setdefault("first_frame_image_url", image_url)

    if last_image_url:
        enriched.setdefault("last_image", last_image_url)
        enriched.setdefault("last_frame_image_url", last_image_url)
        enriched.setdefault("end_image_url", last_image_url)

    if isinstance(enriched.get("aspect_ratio"), str) and enriched.get("aspect_ratio"):
        enriched.setdefault("ratio", enriched["aspect_ratio"])

    return enriched


def _build_ui_media_payload(saved_file: str) -> Dict[str, Any]:
    if not saved_file:
        return {}

    if folder_paths is not None:
        output_root = folder_paths.get_output_directory()
    else:
        output_root = os.path.join(os.getcwd(), "output")

    folder = os.path.dirname(saved_file)
    subfolder = os.path.relpath(folder, output_root).replace("\\", "/")
    if subfolder == ".":
        subfolder = ""

    filename = os.path.basename(saved_file)
    media_entry = {
        "filename": filename,
        "subfolder": subfolder,
        "type": "output",
    }

    return {
        "videos": [media_entry],
        "gifs": [media_entry],
    }


def _upload_media(api_config: Dict[str, Any], local_path: str) -> str:
    if not os.path.isfile(local_path):
        raise AtlasCloudApiError(f"Media file not found: {local_path}")

    api_key = api_config["api_key"]
    timeout_seconds = int(api_config["timeout_seconds"])
    base_url = api_config["base_url"]

    endpoint = f"{base_url}/api/v1/model/uploadMedia"
    response = None
    data: Dict[str, Any] = {}
    for attempt in range(3):
        with open(local_path, "rb") as file_obj:
            response = requests.post(
                endpoint,
                headers=_auth_headers(api_key, content_type=False),
                files={"file": file_obj},
                timeout=timeout_seconds,
            )

        data = _safe_json(response)

        # Retry transient gateway/proxy failures.
        if response.status_code in {502, 503, 504} and attempt < 2:
            time.sleep(1 + attempt)
            continue
        break

    if response is None:
        raise AtlasCloudApiError("Upload failed: no HTTP response received.")

    _raise_for_http_error(response, data, "Upload")

    media_url = data.get("url")
    if not media_url and isinstance(data.get("data"), dict):
        payload = data["data"]
        media_url = payload.get("url") or payload.get("download_url")

    # Some providers may return top-level download_url.
    if not media_url:
        media_url = data.get("download_url")

    if not media_url:
        raise AtlasCloudApiError(
            f"Upload did not return a media URL: {json.dumps(data, ensure_ascii=True)}"
        )

    return str(media_url)


def _submit_video_task(
    api_config: Dict[str, Any],
    model: str,
    prompt: str,
    params: Dict[str, Any],
    image_url: str = "",
    last_image_url: str = "",
) -> Tuple[str, str]:
    api_key = api_config["api_key"]
    timeout_seconds = int(api_config["timeout_seconds"])
    base_url = api_config["base_url"]

    payload: Dict[str, Any] = {
        "model": model.strip(),
        "prompt": prompt,
    }

    payload.update(params or {})

    if image_url.strip():
        payload["image_url"] = image_url.strip()

    if last_image_url.strip():
        payload["last_image_url"] = last_image_url.strip()

    endpoint = f"{base_url}/api/v1/model/generateVideo"
    headers = _auth_headers(api_key)

    sent_payload = dict(payload)
    used_compat_aliases = False

    # Some model backends are picky about i2v field naming. Try alias-rich payload first.
    if _is_i2v_model(model):
        sent_payload = _add_i2v_compat_aliases(payload, image_url.strip(), last_image_url.strip())
        used_compat_aliases = True

    response = requests.post(
        endpoint,
        headers=headers,
        json=sent_payload,
        timeout=timeout_seconds,
    )
    data = _safe_json(response)

    # If aliases are rejected, retry once with strict baseline documented payload.
    if response.status_code >= 400 and used_compat_aliases and _is_param_rejection(data):
        response = requests.post(
            endpoint,
            headers=headers,
            json=payload,
            timeout=timeout_seconds,
        )
        data = _safe_json(response)
        sent_payload = dict(payload)
        used_compat_aliases = False

    _raise_for_http_error(response, data, "Submit")

    prediction_id = _extract_prediction_id(data)
    if not prediction_id:
        raise AtlasCloudApiError(
            f"Submit succeeded but no prediction id found: {json.dumps(data, ensure_ascii=True)}"
        )

    debug = {
        "request_sent": sent_payload,
        "request_baseline": payload,
        "compat_aliases_used": used_compat_aliases,
        "response": data,
    }
    return prediction_id, json.dumps(debug, ensure_ascii=True)


def _poll_prediction(
    api_config: Dict[str, Any],
    prediction_id: str,
    poll_interval_seconds: int,
    max_wait_seconds: int,
) -> Dict[str, Any]:
    api_key = api_config["api_key"]
    timeout_seconds = int(api_config["timeout_seconds"])
    base_url = api_config["base_url"]

    endpoint = f"{base_url}/api/v1/model/prediction/{prediction_id}"

    started_at = time.time()
    while True:
        response = requests.get(
            endpoint,
            headers=_auth_headers(api_key),
            timeout=timeout_seconds,
        )
        data = _safe_json(response)
        if response.status_code >= 400:
            # Policy moderation blocks can be returned as HTTP 400 during polling.
            # Return a structured failed payload so the workflow finishes gracefully.
            message = _extract_error_text(data)
            if response.status_code == 400:
                return {
                    "id": prediction_id,
                    "status": "failed",
                    "outputs": [],
                    "error": message,
                }

            _raise_for_http_error(response, data, "Polling")

        payload = data.get("data", {}) if isinstance(data, dict) else {}
        status = str(payload.get("status", "")).lower()

        if status in {"completed", "succeeded", "failed"}:
            outputs = payload.get("outputs") if isinstance(payload, dict) else None
            if status in {"completed", "succeeded"} and (not isinstance(outputs, list) or not outputs):
                # Fallback to result endpoint when prediction endpoint completes without direct outputs.
                result_payload = _result_endpoint_fetch(api_config, prediction_id)
                if isinstance(result_payload, dict):
                    result_outputs = result_payload.get("outputs")
                    if isinstance(result_outputs, list) and result_outputs:
                        payload["outputs"] = result_outputs
            return payload

        elapsed = time.time() - started_at
        if elapsed >= max_wait_seconds:
            return {
                "id": prediction_id,
                "status": "timeout",
                "outputs": [],
                "error": f"Timed out after {max_wait_seconds}s",
            }

        time.sleep(max(1, poll_interval_seconds))


def _primary_output(payload: Dict[str, Any]) -> str:
    outputs = payload.get("outputs")
    if isinstance(outputs, list) and outputs:
        return str(outputs[0])
    return ""


class AtlasCloudApiConfigNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                        "password": True,
                        "tooltip": "Leave empty to use ATLASCLOUD_API_KEY environment variable.",
                    },
                ),
                "base_url": ("STRING", {"default": DEFAULT_BASE_URL, "multiline": False}),
                "timeout_seconds": ("INT", {"default": 60, "min": 5, "max": 300, "step": 1}),
            }
        }

    RETURN_TYPES = ("ATLAS_CONFIG", "STRING")
    RETURN_NAMES = ("api_config", "summary")
    FUNCTION = "build"
    CATEGORY = BRAND_CATEGORY

    def build(self, api_key: str, base_url: str, timeout_seconds: int):
        key = _resolve_api_key(api_key)

        config = {
            "api_key": key,
            "base_url": _normalize_base_url(base_url),
            "timeout_seconds": int(timeout_seconds),
        }
        summary = f"Geekatplay Studio AtlasCloud config ready: {config['base_url']}"
        return (config, summary)


class AtlasCloudTextPromptNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"default": "", "multiline": True}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("prompt",)
    FUNCTION = "load_prompt"
    CATEGORY = BRAND_CATEGORY

    def load_prompt(self, prompt: str):
        cleaned = (prompt or "").strip()
        if not cleaned:
            raise AtlasCloudApiError("Prompt cannot be empty.")
        return (cleaned,)


class AtlasCloudMediaInputNode:
    @classmethod
    def INPUT_TYPES(cls):
        files = _available_input_files()
        if not files:
            files = ["<upload_or_add_file_to_input_folder>"]
        return {
            "required": {
                "media_file": (
                    files,
                    {
                        "image_upload": True,
                        "tooltip": "Pick media from ComfyUI input folder or use upload button.",
                    },
                ),
                "media_url_override": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": False,
                        "tooltip": "Optional: provide direct http(s) URL to skip local file selection.",
                    },
                ),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("media_path_or_url",)
    FUNCTION = "load_media"
    CATEGORY = BRAND_CATEGORY

    def load_media(self, media_file: str, media_url_override: str):
        override = (media_url_override or "").strip()
        if override.startswith("http://") or override.startswith("https://"):
            return (override,)

        value = (media_file or "").strip()
        if not value:
            raise AtlasCloudApiError("Media path or URL cannot be empty.")
        if value.startswith("<upload_or_add_file_to_input_folder>"):
            raise AtlasCloudApiError("Please upload/select a file or provide media_url_override.")

        if folder_paths is not None:
            value = os.path.join(folder_paths.get_input_directory(), value)
        return (value,)


class AtlasCloudResolveMediaNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "media_path_or_url": ("STRING", {"default": "", "multiline": False}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("media_url", "source")
    FUNCTION = "resolve"
    CATEGORY = BRAND_CATEGORY

    def resolve(self, api_config: Dict[str, Any], media_path_or_url: str):
        source = (media_path_or_url or "").strip()
        if not source:
            raise AtlasCloudApiError("media_path_or_url cannot be empty.")

        if source.startswith("http://") or source.startswith("https://"):
            return (source, "url")

        media_url = _upload_media(api_config, source)
        return (media_url, "uploaded")


class AtlasCloudSeedanceParamsNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "resolution": (["480p", "720p", "1080p", "1440p"], {"default": "720p"}),
                "aspect_ratio": (
                    ["Auto", "16:9", "9:16", "4:3", "3:4", "1:1", "21:9"],
                    {"default": "16:9"},
                ),
                "duration_seconds": ("INT", {"default": 5, "min": 1, "max": 60, "step": 1}),
                "generate_audio": ("BOOLEAN", {"default": False}),
                "watermark": ("BOOLEAN", {"default": False}),
                "return_last_frame": ("BOOLEAN", {"default": False}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 2147483647, "step": 1}),
                "negative_prompt": ("STRING", {"default": "", "multiline": True}),
                "extra_params_json": (
                    "STRING",
                    {
                        "default": "{}",
                        "multiline": True,
                    },
                ),
            }
        }

    RETURN_TYPES = ("ATLAS_PARAMS", "STRING")
    RETURN_NAMES = ("params", "params_json")
    FUNCTION = "build"
    CATEGORY = BRAND_CATEGORY

    def build(
        self,
        resolution: str,
        aspect_ratio: str,
        duration_seconds: int,
        generate_audio: bool,
        watermark: bool,
        return_last_frame: bool,
        seed: int,
        negative_prompt: str,
        extra_params_json: str,
    ):
        params: Dict[str, Any] = {
            "resolution": resolution,
            "duration": int(duration_seconds),
            "generate_audio": bool(generate_audio),
            "watermark": bool(watermark),
            "return_last_frame": bool(return_last_frame),
        }

        if aspect_ratio != "Auto":
            params["aspect_ratio"] = aspect_ratio

        if int(seed) >= 0:
            params["seed"] = int(seed)

        cleaned_negative = (negative_prompt or "").strip()
        # Guard against malformed workflow state where '{}' leaks into negative prompt widget.
        if cleaned_negative in {"{}", "null", "None"}:
            cleaned_negative = ""
        if cleaned_negative:
            params["negative_prompt"] = cleaned_negative

        extra = _parse_json_object(extra_params_json, "extra_params_json")
        params.update(extra)

        return (params, json.dumps(params, ensure_ascii=True))


class AtlasCloudSubmitTextToVideoNode:
    MODEL_OPTIONS = [
        "Auto (Recommended)",
        "Seedance 2.0 Quality",
        "Seedance 2.0 Fast",
    ]
    MODEL_MAP = {
        "Auto (Recommended)": "bytedance/seedance-2.0/text-to-video",
        "Seedance 2.0 Quality": "bytedance/seedance-2.0/text-to-video",
        "Seedance 2.0 Fast": "bytedance/seedance-2.0-fast/text-to-video",
    }

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "prompt": ("STRING", {"default": "", "multiline": True}),
                "params": ("ATLAS_PARAMS",),
                "model_profile": (cls.MODEL_OPTIONS, {"default": "Auto (Recommended)"}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("prediction_id", "submit_response_json")
    FUNCTION = "submit"
    CATEGORY = BRAND_CATEGORY

    def submit(self, api_config: Dict[str, Any], prompt: str, params: Dict[str, Any], model_profile: str):
        cleaned_prompt = (prompt or "").strip()
        if not cleaned_prompt:
            raise AtlasCloudApiError("prompt cannot be empty.")
        model = self.MODEL_MAP.get(model_profile, "bytedance/seedance-2.0/text-to-video")
        prediction_id, raw_json = _submit_video_task(api_config, model, cleaned_prompt, params)
        return (prediction_id, raw_json)


class AtlasCloudSubmitImageToVideoNode:
    MODEL_OPTIONS = [
        "Auto (Recommended)",
        "Seedance 2.0 Quality",
        "Seedance 2.0 Fast",
    ]
    MODEL_MAP = {
        "Auto (Recommended)": "bytedance/seedance-2.0/image-to-video",
        "Seedance 2.0 Quality": "bytedance/seedance-2.0/image-to-video",
        "Seedance 2.0 Fast": "bytedance/seedance-2.0-fast/image-to-video",
    }

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "first_image_url": ("STRING", {"default": "", "multiline": False}),
                "prompt": ("STRING", {"default": "", "multiline": True}),
                "params": ("ATLAS_PARAMS",),
                "model_profile": (cls.MODEL_OPTIONS, {"default": "Auto (Recommended)"}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("prediction_id", "submit_response_json")
    FUNCTION = "submit"
    CATEGORY = BRAND_CATEGORY

    def submit(
        self,
        api_config: Dict[str, Any],
        first_image_url: str,
        prompt: str,
        params: Dict[str, Any],
        model_profile: str,
    ):
        image_url = (first_image_url or "").strip()
        if not image_url:
            raise AtlasCloudApiError("first_image_url cannot be empty.")

        cleaned_prompt = (prompt or "").strip()
        model = self.MODEL_MAP.get(model_profile, "bytedance/seedance-2.0/image-to-video")
        prediction_id, raw_json = _submit_video_task(
            api_config=api_config,
            model=model,
            prompt=cleaned_prompt,
            params=params,
            image_url=image_url,
        )
        return (prediction_id, raw_json)


class AtlasCloudSubmitFirstLastFrameToVideoNode:
    MODEL_OPTIONS = [
        "Auto (Recommended)",
        "Seedance 2.0 Quality",
        "Seedance 2.0 Fast",
    ]
    MODEL_MAP = {
        "Auto (Recommended)": "bytedance/seedance-2.0/image-to-video",
        "Seedance 2.0 Quality": "bytedance/seedance-2.0/image-to-video",
        "Seedance 2.0 Fast": "bytedance/seedance-2.0-fast/image-to-video",
    }

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "first_image_url": ("STRING", {"default": "", "multiline": False}),
                "last_image_url": ("STRING", {"default": "", "multiline": False}),
                "prompt": ("STRING", {"default": "", "multiline": True}),
                "params": ("ATLAS_PARAMS",),
                "model_profile": (cls.MODEL_OPTIONS, {"default": "Auto (Recommended)"}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("prediction_id", "submit_response_json")
    FUNCTION = "submit"
    CATEGORY = BRAND_CATEGORY

    def submit(
        self,
        api_config: Dict[str, Any],
        first_image_url: str,
        last_image_url: str,
        prompt: str,
        params: Dict[str, Any],
        model_profile: str,
    ):
        first_url = (first_image_url or "").strip()
        last_url = (last_image_url or "").strip()
        if not first_url:
            raise AtlasCloudApiError("first_image_url cannot be empty.")
        if not last_url:
            raise AtlasCloudApiError("last_image_url cannot be empty.")

        cleaned_prompt = (prompt or "").strip()
        model = self.MODEL_MAP.get(model_profile, "bytedance/seedance-2.0/image-to-video")
        prediction_id, raw_json = _submit_video_task(
            api_config=api_config,
            model=model,
            prompt=cleaned_prompt,
            params=params,
            image_url=first_url,
            last_image_url=last_url,
        )
        return (prediction_id, raw_json)


class AtlasCloudGetPredictionNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "prediction_id": ("STRING", {"default": "", "multiline": False}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("status", "primary_output_url", "outputs_json", "error")
    FUNCTION = "check"
    CATEGORY = BRAND_CATEGORY

    def check(self, api_config: Dict[str, Any], prediction_id: str):
        result = _poll_prediction(
            api_config=api_config,
            prediction_id=(prediction_id or "").strip(),
            poll_interval_seconds=1,
            max_wait_seconds=1,
        )
        status = str(result.get("status", ""))
        output = _primary_output(result)
        outputs = result.get("outputs", [])
        error = str(result.get("error", "") or "")
        return (status, output, json.dumps(outputs, ensure_ascii=True), error)


class AtlasCloudWaitPredictionNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_config": ("ATLAS_CONFIG",),
                "prediction_id": ("STRING", {"default": "", "multiline": False}),
                # Keep bounds broad to support older serialized widget orders in existing workflows.
                "poll_interval_seconds": ("INT", {"default": 5, "min": 1, "max": 3600, "step": 1}),
                "max_wait_seconds": ("INT", {"default": 300, "min": 1, "max": 7200, "step": 1}),
                "auto_save": ("BOOLEAN", {"default": True}),
                "save_subfolder": ("STRING", {"default": "atlascloud", "multiline": False}),
                "filename_prefix": ("STRING", {"default": "seedance", "multiline": False}),
                "output_format": (["source", "mp4", "mov", "webm", "mkv", "avi"], {"default": "source"}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = (
        "status",
        "primary_output_url",
        "outputs_json",
        "error",
        "saved_file",
        "save_status",
    )
    FUNCTION = "wait"
    CATEGORY = BRAND_CATEGORY

    def wait(
        self,
        api_config: Dict[str, Any],
        prediction_id: str,
        poll_interval_seconds: int,
        max_wait_seconds: int,
        auto_save: bool,
        save_subfolder: str,
        filename_prefix: str,
        output_format: str,
    ):
        poll_interval_seconds = int(poll_interval_seconds)
        max_wait_seconds = int(max_wait_seconds)

        # Backward-compatibility: some saved workflows can deserialize these two values swapped.
        if poll_interval_seconds > 60 and max_wait_seconds <= 60:
            poll_interval_seconds, max_wait_seconds = max_wait_seconds, poll_interval_seconds

        poll_interval_seconds = max(1, min(poll_interval_seconds, 3600))
        max_wait_seconds = max(5, min(max_wait_seconds, 7200))

        result = _poll_prediction(
            api_config=api_config,
            prediction_id=(prediction_id or "").strip(),
            poll_interval_seconds=poll_interval_seconds,
            max_wait_seconds=max_wait_seconds,
        )
        status = str(result.get("status", ""))
        output = _primary_output(result)
        outputs = result.get("outputs", [])
        error = str(result.get("error", "") or "")
        saved_file = ""
        save_status = "not_saved"

        if bool(auto_save) and status in {"completed", "succeeded"} and output:
            saved_file, save_status = _save_result_video(
                result_url=output,
                subfolder=save_subfolder,
                filename_prefix=filename_prefix,
                output_format=output_format,
            )

        ui_payload = {}
        if saved_file:
            ui_payload = _build_ui_media_payload(saved_file)

        return {
            "ui": ui_payload,
            "result": (
                status,
                output,
                json.dumps(outputs, ensure_ascii=True),
                error,
                saved_file,
                save_status,
            ),
        }


class AtlasCloudDownloadResultNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "result_url": ("STRING", {"default": "", "multiline": False}),
                "filename": ("STRING", {"default": "atlascloud_seedance.mp4", "multiline": False}),
                "subfolder": ("STRING", {"default": "atlascloud", "multiline": False}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("saved_file",)
    FUNCTION = "download"
    CATEGORY = BRAND_CATEGORY

    def download(self, result_url: str, filename: str, subfolder: str):
        url = (result_url or "").strip()
        if not url:
            raise AtlasCloudApiError("result_url cannot be empty.")

        clean_name = (filename or "atlascloud_seedance.mp4").strip()
        if not clean_name:
            clean_name = "atlascloud_seedance.mp4"

        if folder_paths is not None:
            output_root = folder_paths.get_output_directory()
        else:
            output_root = os.path.join(os.getcwd(), "output")

        target_dir = os.path.join(output_root, (subfolder or "atlascloud").strip() or "atlascloud")
        os.makedirs(target_dir, exist_ok=True)

        target_path = os.path.join(target_dir, clean_name)

        response = requests.get(url, stream=True, timeout=300)
        if response.status_code >= 400:
            data = {}
            try:
                data = response.json()
            except Exception:
                data = {"message": response.text}
            _raise_for_http_error(response, data, "Download")

        with open(target_path, "wb") as output_file:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    output_file.write(chunk)

        return (target_path,)


class AtlasCloudVideoResultOutputNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "status": ("STRING", {"default": ""}),
                "primary_output_url": ("STRING", {"default": ""}),
                "error": ("STRING", {"default": ""}),
                "saved_file": ("STRING", {"default": ""}),
                "save_status": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("final_status", "result_path_or_url")
    FUNCTION = "emit"
    CATEGORY = BRAND_CATEGORY
    OUTPUT_NODE = True

    def emit(
        self,
        status: str,
        primary_output_url: str,
        error: str,
        saved_file: str,
        save_status: str,
    ):
        normalized_status = (status or "").strip().lower()
        err = (error or "").strip()

        resolved = (saved_file or "").strip() or (primary_output_url or "").strip()

        # Do not raise here; return structured status so workflow ends gracefully in UI.
        if normalized_status in {"failed", "timeout"}:
            text = err or "No error details returned by API."
            ui_payload = {
                "text": [
                    f"status={status}",
                    f"save_status={save_status}",
                    f"error={text}",
                ]
            }
            return {
                "ui": ui_payload,
                "result": (status or "failed", resolved or text),
            }

        if not resolved and err:
            ui_payload = {
                "text": [
                    f"status={status or 'unknown'}",
                    f"save_status={save_status}",
                    f"error={err}",
                ]
            }
            return {
                "ui": ui_payload,
                "result": (status or "failed", err),
            }

        if not resolved:
            resolved = "No output URL or saved file path returned."

        ui_payload = {
            "text": [
                f"status={status}",
                f"save_status={save_status}",
                f"result={resolved}",
            ]
        }

        if saved_file:
            ui_payload.update(_build_ui_media_payload(saved_file))

        return {
            "ui": ui_payload,
            "result": (status, resolved),
        }


NODE_CLASS_MAPPINGS = {
    "AtlasCloudApiConfig": AtlasCloudApiConfigNode,
    "AtlasCloudTextPrompt": AtlasCloudTextPromptNode,
    "AtlasCloudMediaInput": AtlasCloudMediaInputNode,
    "AtlasCloudResolveMedia": AtlasCloudResolveMediaNode,
    "AtlasCloudSeedanceParams": AtlasCloudSeedanceParamsNode,
    "AtlasCloudSubmitTextToVideo": AtlasCloudSubmitTextToVideoNode,
    "AtlasCloudSubmitImageToVideo": AtlasCloudSubmitImageToVideoNode,
    "AtlasCloudSubmitFirstLastFrameToVideo": AtlasCloudSubmitFirstLastFrameToVideoNode,
    "AtlasCloudGetPrediction": AtlasCloudGetPredictionNode,
    "AtlasCloudWaitPrediction": AtlasCloudWaitPredictionNode,
    "AtlasCloudDownloadResult": AtlasCloudDownloadResultNode,
    "AtlasCloudVideoResultOutput": AtlasCloudVideoResultOutputNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "AtlasCloudApiConfig": "Geekatplay Studio - AtlasCloud API Config",
    "AtlasCloudTextPrompt": "Geekatplay Studio - AtlasCloud Text Prompt",
    "AtlasCloudMediaInput": "Geekatplay Studio - AtlasCloud Media Input",
    "AtlasCloudResolveMedia": "Geekatplay Studio - AtlasCloud Resolve Media URL",
    "AtlasCloudSeedanceParams": "Geekatplay Studio - AtlasCloud Seedance Params",
    "AtlasCloudSubmitTextToVideo": "Geekatplay Studio - AtlasCloud Submit Text to Video",
    "AtlasCloudSubmitImageToVideo": "Geekatplay Studio - AtlasCloud Submit Image to Video",
    "AtlasCloudSubmitFirstLastFrameToVideo": "Geekatplay Studio - AtlasCloud Submit First+Last Frame to Video",
    "AtlasCloudGetPrediction": "Geekatplay Studio - AtlasCloud Get Prediction",
    "AtlasCloudWaitPrediction": "Geekatplay Studio - AtlasCloud Wait Prediction",
    "AtlasCloudDownloadResult": "Geekatplay Studio - AtlasCloud Download Result",
    "AtlasCloudVideoResultOutput": "Geekatplay Studio - AtlasCloud Video Result (Output)",
}
