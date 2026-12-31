"""Allowed paths from the pinned official ComfyUI NVIDIA archive only."""
PY = 'python_embeded'
SITE = PY+'/Lib/site-packages/'
COMFY = ('alembic_db api_server app blueprints comfy comfy_api comfy_api_nodes comfy_config '
         'comfy_execution comfy_extras middleware utils alembic.ini comfyui_version.py cuda_malloc.py '
         'default_workflow.json execution.py folder_paths.py hook_breaker_ac10a0.py latent_preview.py '
         'LICENSE main.py node_helpers.py nodes.py protocol.py pyproject.toml README.md requirements.txt server.py').split()


def runtime_file(path):
    parts = path.split('/')
    if any(x.lower().startswith('.git') or x == '__pycache__' for x in parts):
        return False
    if parts[-1] in ('direct_url.json', 'RECORD') or path.endswith(('.pyc', '.pyo')):
        return False
    if parts[0] == 'ComfyUI':
        return parts[1] in COMFY or path.startswith('ComfyUI/models/configs/')
    if parts[0] != PY:
        return False
    if len(parts) == 2:
        return path.endswith(('.pyd', '.exe', '.dll', '.zip', '._pth', '.cat', 'LICENSE.txt'))
    return path.startswith(SITE) and not parts[3].startswith(('pygit2', 'comfyui_embedded_docs'))
