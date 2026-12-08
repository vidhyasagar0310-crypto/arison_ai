from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path

import httpx

from app.tools.sandbox import WorkspaceSandbox


def _unload_ollama_vram_sync(ollama_base_url: str) -> None:
    """Unload active Ollama models (keep_alive=0) to free 6GB VRAM before local SDXL-Turbo."""
    base = ollama_base_url.rstrip("/")
    try:
        with httpx.Client(timeout=5.0) as client:
            ps = client.get(f"{base}/api/ps")
            if ps.status_code != 200:
                return
            for item in ps.json().get("models", []):
                name = str(item.get("name", ""))
                if name:
                    client.post(f"{base}/api/generate", json={"model": name, "keep_alive": 0})
    except httpx.HTTPError:
        return


def generate_image(
    sandbox: WorkspaceSandbox,
    prompt: str,
    provider: str = "auto",
    ollama_base_url: str = "http://localhost:11434",
) -> str:
    """Tier 2 image generation (Cloud Gemini/Replicate or local SDXL-Turbo after VRAM unload)."""
    assets_dir = sandbox.resolve_path("assets")
    assets_dir.mkdir(parents=True, exist_ok=True)
    filename = f"img_{uuid.uuid4().hex[:10]}.png"
    out_path = assets_dir / filename
    project_slug = sandbox.project_root.name

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if provider in ("auto", "gemini") and gemini_key:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={gemini_key}"
        try:
            with httpx.Client(timeout=45.0) as client:
                resp = client.post(url, json={"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}})
                resp.raise_for_status()
                b64 = resp.json()["predictions"][0]["bytesBase64Encoded"]
                out_path.write_bytes(base64.b64decode(b64))
                return f"Generated image saved to assets/{filename}\n[MEDIA_ASSET:image:/api/projects/{project_slug}/assets/{filename}]"
        except Exception as exc:
            if provider == "gemini":
                return f"Gemini image generation failed: {exc}"

    if provider in ("auto", "local"):
        _unload_ollama_vram_sync(ollama_base_url)
        try:
            import torch
            from diffusers import AutoPipelineForText2Image

            pipe = AutoPipelineForText2Image.from_pretrained("stabilityai/sdxl-turbo", torch_dtype=torch.float16, variant="fp16").to("cuda")
            image = pipe(prompt=prompt, num_inference_steps=2, guidance_scale=0.0).images[0]
            image.save(out_path)
            del pipe
            torch.cuda.empty_cache()
            return f"Generated local SDXL-Turbo image saved to assets/{filename}\n[MEDIA_ASSET:image:/api/projects/{project_slug}/assets/{filename}]"
        except ImportError:
            return "Image generation requires GEMINI_API_KEY in .env or local 'diffusers' + 'torch' installed."
        except Exception as exc:
            return f"Local image generation failed: {exc}"

    return "No image provider configured. Set GEMINI_API_KEY in .env or install diffusers."


def generate_video(sandbox: WorkspaceSandbox, prompt: str) -> str:
    """Tier 2 Cloud-only video generation (always approval-gated before spending credits)."""
    token = os.getenv("REPLICATE_API_TOKEN", "").strip()
    if not token:
        return "Video generation is Cloud API only. Set REPLICATE_API_TOKEN in .env to enable."

    assets_dir = sandbox.resolve_path("assets")
    assets_dir.mkdir(parents=True, exist_ok=True)
    filename = f"vid_{uuid.uuid4().hex[:10]}.mp4"
    project_slug = sandbox.project_root.name

    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                "https://api.replicate.com/v1/predictions",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"input": {"prompt": prompt}},
            )
            resp.raise_for_status()
            data = resp.json()
            video_url = data.get("output")
            if isinstance(video_url, str) and video_url.startswith("http"):
                media = client.get(video_url)
                media.raise_for_status()
                (assets_dir / filename).write_bytes(media.content)
                return f"Generated video saved to assets/{filename}\n[MEDIA_ASSET:video:/api/projects/{project_slug}/assets/{filename}]"
            return f"Video job queued on Replicate (id={data.get('id', 'unknown')})."
    except httpx.HTTPError as exc:
        return f"Cloud video generation failed: {exc}"
