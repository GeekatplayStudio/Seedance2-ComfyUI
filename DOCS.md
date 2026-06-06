# Geekatplay Studio Seedance2 ComfyUI Documentation

## Overview

This document provides implementation details, operational behavior, and troubleshooting guidance for the Geekatplay Studio branded AtlasCloud Seedance custom node package.

The system supports three generation modes:
1. Text to Video
2. Image to Video
3. First + Last Frame to Video

## Architecture

The integration uses an async AtlasCloud workflow:
1. Submit request to generateVideo
2. Receive prediction ID
3. Poll prediction endpoint until completion/failure/timeout
4. Retrieve output URL(s)
5. Optionally auto-save and convert output locally

### API Helpers

Core helper responsibilities in atlascloud_seedance_nodes.py:

- _normalize_base_url
: Normalizes protocol and trailing slash behavior.

- _auth_headers
: Builds Authorization and optional content-type headers.

- _safe_json
: Parses JSON safely and maps non-JSON error responses (for example HTML 502 pages) to structured error payloads.

- _raise_for_http_error
: Maps status and message patterns to clear user-facing exceptions.

- _upload_media
: Uploads local media with retry for transient 502/503/504 failures.

- _submit_video_task
: Submits payload and applies compatibility alias strategy for i2v field naming variance.

- _poll_prediction
: Poll loop with timeout and policy-aware failed-payload handling.

- _save_result_video
: Downloads output and optionally converts using ffmpeg.

- _build_ui_media_payload
: Emits Comfy-compatible preview metadata.

## Node Contracts

### API Config

Inputs:
- api_key (hidden/password widget)
- base_url
- timeout_seconds

Behavior:
- If api_key is empty, falls back to ATLASCLOUD_API_KEY.
- Rejects obvious placeholder values.

Outputs:
- api_config object
- summary string

### Media Input + Resolve Media URL

Media Input supports file selection from Comfy input directory and URL override.

Resolve Media URL behavior:
- If input is http/https, passes through unchanged.
- If local path, uploads to AtlasCloud and returns remote media URL.

### Seedance Params

Builds model parameters:
- resolution
- aspect_ratio
- duration
- generate_audio
- watermark
- return_last_frame
- seed
- negative_prompt
- extra_params_json (merged)

### Submit Nodes

There are dedicated submit nodes for:
- text-to-video
- image-to-video
- first+last-frame-to-video

All return:
- prediction_id
- submit_response_json (debug payload)

### Wait Prediction

Polls until done/failed/timeout and returns:
- status
- primary_output_url
- outputs_json
- error
- saved_file
- save_status

If auto_save is enabled and output exists:
- file is downloaded to Comfy output
- format conversion runs when requested and ffmpeg is available

### Video Result Output Node

This is an explicit Comfy OUTPUT_NODE and should be the terminal node in workflows.

Behavior:
- Never throws hard exceptions for failed/timeout states.
- Emits status/error text and result path/URL.

## Error Handling Strategy

### Authentication

401/403 or API-key-related errors are surfaced as invalid/unauthorized API key failures.

### Credits and Limits

402/429 and credit/rate-limit messages are surfaced with clear balance/rate-limit guidance.

### Policy Blocks

Moderation and policy restrictions can appear during polling.
These are converted to structured failed payloads instead of hard crashes.

### Gateway/Proxy Failures

Non-JSON 5xx responses are parsed safely and include text snippets in structured error messages.
Upload path retries transient 502/503/504 cases up to 3 attempts.

## Environment Variables

- ATLASCLOUD_API_KEY
: Preferred method for API key injection in production or shared environments.

## Recommended Operational Defaults

- Keep generate_audio disabled unless needed.
- For portrait-first image workflows, use aspect_ratio 9:16.
- Use auto_save=true to keep local artifacts and easier troubleshooting.

## Troubleshooting

### Unauthorized Upload

Checklist:
1. Ensure API key is real (not placeholder text).
2. If using env var, confirm ComfyUI process sees ATLASCLOUD_API_KEY.
3. Rotate key if it was exposed publicly.

### Cloudflare 502 During Upload

- Retry is automatic for transient 502/503/504.
- Re-run the workflow if all retries still fail.
- Verify base_url is https://api.atlascloud.ai.

### No Preview in UI

- Confirm Wait Prediction had auto_save enabled and saved_file is non-empty.
- Confirm output path is under Comfy output directory.

### Prompt Has No Outputs

- Ensure the workflow ends with Geekatplay Studio - AtlasCloud Video Result (Output).

## Extending the Package

Safe extension points:
- Add additional model profile values to submit node MODEL_MAP.
- Add provider-specific parameter aliases in _add_i2v_compat_aliases.
- Add new workflow templates under workflows/.

When extending:
- Keep node class keys stable for backward compatibility.
- Prefer additive changes over replacing existing node contracts.

## Versioning Guidance

Use semantic versioning for releases:
- PATCH for bug fixes
- MINOR for new nodes or non-breaking features
- MAJOR for breaking node contract changes

## Maintainer Notes

This project is branded and maintained by Geekatplay Studio.
For branding consistency, keep category/display names under:
- Geekatplay Studio/AtlasCloud Seedance
- Geekatplay Studio - AtlasCloud ...
