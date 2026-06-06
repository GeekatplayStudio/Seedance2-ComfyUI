# Geekatplay Studio Seedance2 for ComfyUI

Geekatplay Studio branded custom nodes for AtlasCloud Seedance video generation in ComfyUI.

This package includes complete workflows for:
1. Text to Video
2. Image to Video
3. First + Last Frame to Video

## Features

- Geekatplay Studio branded node category and display names.
- Password-masked API key input with environment variable fallback.
- Comfy-style media file picker with upload button support.
- Guided model profile dropdowns (Auto, Quality, Fast).
- Async submit/poll pipeline with graceful status reporting.
- Auto-save generated videos to Comfy output.
- Optional format conversion through ffmpeg.
- Explicit output node for queue-safe workflow execution.
- Robust error classification for auth, credit, policy, and transient network failures.

## AtlasCloud Endpoints Used

- Base URL: https://api.atlascloud.ai
- Submit generation: POST /api/v1/model/generateVideo
- Upload local media: POST /api/v1/model/uploadMedia
- Poll prediction: GET /api/v1/model/prediction/{prediction_id}
- Result fallback: GET /api/v1/model/result/{request_id}

## Installation

### Recommended

1. Place this folder in ComfyUI/custom_nodes/seedance2-atlascloud.
2. Run install.bat.
3. Restart ComfyUI.

### Manual

1. Open a terminal in this folder.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Restart ComfyUI.

## Quick Start

1. Import a workflow from the workflows folder.
2. Open Geekatplay Studio - AtlasCloud API Config.
3. Set api_key directly, or leave empty and set ATLASCLOUD_API_KEY in your environment.
4. Run the graph and inspect the final Geekatplay output node.

## Included Workflows

- workflows/atlascloud_seedance_text_to_video.workflow.json
- workflows/atlascloud_seedance_image_to_video.workflow.json
- workflows/atlascloud_seedance_first_last_frame_to_video.workflow.json

## Node Catalog

- Geekatplay Studio - AtlasCloud API Config
- Geekatplay Studio - AtlasCloud Text Prompt
- Geekatplay Studio - AtlasCloud Media Input
- Geekatplay Studio - AtlasCloud Resolve Media URL
- Geekatplay Studio - AtlasCloud Seedance Params
- Geekatplay Studio - AtlasCloud Submit Text to Video
- Geekatplay Studio - AtlasCloud Submit Image to Video
- Geekatplay Studio - AtlasCloud Submit First+Last Frame to Video
- Geekatplay Studio - AtlasCloud Get Prediction
- Geekatplay Studio - AtlasCloud Wait Prediction
- Geekatplay Studio - AtlasCloud Download Result
- Geekatplay Studio - AtlasCloud Video Result (Output)

## Workflow Patterns

### Text to Video

1. API Config
2. Text Prompt
3. Seedance Params
4. Submit Text to Video
5. Wait Prediction
6. Video Result (Output)

### Image to Video

1. API Config
2. Media Input (first frame)
3. Resolve Media URL
4. Text Prompt
5. Seedance Params
6. Submit Image to Video
7. Wait Prediction
8. Video Result (Output)

### First + Last Frame to Video

1. API Config
2. Media Input (first frame)
3. Resolve Media URL (first)
4. Media Input (last frame)
5. Resolve Media URL (last)
6. Text Prompt
7. Seedance Params
8. Submit First+Last Frame to Video
9. Wait Prediction
10. Video Result (Output)

## Output and Auto-Save Behavior

Wait Prediction can automatically save output files with:

- auto_save
- save_subfolder
- filename_prefix
- output_format: source, mp4, mov, webm, mkv, avi

If output_format differs from source, ffmpeg is used when available.

The output node returns:
- final status
- saved local path when available
- fallback URL when not locally saved

## Error Handling Notes

This package includes defensive handling for:

- Placeholder API key values.
- Invalid/unauthorized API keys.
- Rate limit and insufficient credit conditions.
- Policy blocks returned during polling.
- Non-JSON 5xx responses from gateway/proxy layers.
- Upload retries for transient 502, 503, and 504 errors.

## Security Best Practices

- Prefer ATLASCLOUD_API_KEY in environment variables.
- Do not commit real API keys into workflow JSON or screenshots.
- Rotate keys immediately if exposed in logs or shared files.

## Compatibility

- ComfyUI custom nodes
- Python dependency: requests>=2.31.0
- Optional: ffmpeg in PATH for format conversion

## Documentation

For deeper implementation details, troubleshooting, and extension notes, see DOCS.md.

## Credits

Developed and branded by Geekatplay Studio.
