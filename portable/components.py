"""Pinned input bytes, never paths to a user's installation."""
from pathlib import Path
import hashlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / '.portable'
ARCHIVE = 'ComfyUI_windows_portable_nvidia.7z'
BASE = 'sd_xl_base_1.0.safetensors'
ILL = 'Illustrious-XL-v1.0.safetensors'
EDIT = 'SDXL-Inpainting-0.1-local-fp16.safetensors'
BI = 'birefnet.safetensors'
UNET = 'unet/diffusion_pytorch_model.fp16.safetensors'
MODELS = {BASE: 'checkpoints', ILL: 'checkpoints', EDIT: 'checkpoints', BI: 'background_removal'}
HF = {
    'base': ('stabilityai/stable-diffusion-xl-base-1.0', '462165984030d82259a11f4367a4eed129e94a7b', BASE),
    'ill': ('OnomaAIResearch/Illustrious-XL-v1.0', '89d625482edf06d545b740265482f5c8fb2cadb0', ILL),
    'bi': ('Comfy-Org/BiRefNet', '884af709e9b795d89dafbf97f29c8d6a2386f5c6', 'background_removal/'+BI),
    'inpaint': ('diffusers/stable-diffusion-xl-1.0-inpainting-0.1', '115134f363124c53c7d878647567d04daf26e41e', UNET),
}
INPUTS = {
    ARCHIVE: ('ee186ed7678eba4ce4afde6c1d4c0ff8eff708043fa7bf926c2bdb28e7b59f1d',
              'https://github.com/Comfy-Org/ComfyUI/releases/download/v0.50.0/'+ARCHIVE),
    EDIT: ('ff312d869eba818622430a8efdd8c0687255658a4c8b5c599f56332095c6d0a0',
           'Local conversion of FP16 inpainting UNet + SDXL Base CLIP and VAE. See verify_model.py.'),
    'argos.model': ('62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d',
                    'https://argos-net.com/v1/translate-zh_en-1_9.argosmodel'),
    'new.whl': ('d0afb4e99871a7561d4ac2e8014b7641987f73a79c2c5a3455327f05ccf4ef42',
                'https://files.pythonhosted.org/packages/47/fd/f380317a25375cbf461efd4ca766c34c73a338547280858463779735da52/ctranslate2-4.9.5-cp313-cp313-win_amd64.whl'),
    'sp.whl': ('74f0ee601047c0c12a783088b51be4e6214a62ecd9e02278c477433cd16e0ed9',
               'https://files.pythonhosted.org/packages/09/fa/d2d6369257fd2f0de616b1c7110b73fab409ef61b14f1b9e0010ed325914/sentencepiece-0.2.2-cp313-cp313-win_amd64.whl'),
}
for (key, (repo, rev, name)), digest, card in zip(HF.items(), [
    '31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b',
    '735cf3fefcbdc4f7817f53247e38b836ffd27c7641af6d8daa21d245242cb4bd',
    '9ab37426bf4de0567af6b5d21b16151357149139362e6e8992021b8ce356a154',
    '6470840731e98cc16713ddf3ac7ee458c9fdbcb881a98c6727cd4a938f227d3f'
], [
    '40d263065b8a3e9a41996c257e11463fd97ae956ebf4e3f8b9625e0d78183893',
    '65bae523e04ea25d08f9a06beda888b5376eedd9915ac8600b97307ebe1db8b6',
    '8b944bdd97a09fe3181e860a0d0a2958d580546b114753d6e9511596da7b7dd5',
    '80f91748ac64a5f0a72d7b133fc6a2ff5291a35464ea341960b8c23ea59affa4'
], strict=True):
    INPUTS[UNET if name == UNET else Path(name).name] = digest, f'https://huggingface.co/{repo}/resolve/{rev}/{name}'
    INPUTS[key+'.md'] = card, f'https://huggingface.co/{repo}/raw/{rev}/README.md'

NOTICES = {
    'spandrel-license': ('7458e7c247ac7470a4a892b7db02cd04f50cc105142561e28db1f5a7001d4fce',
                         'https://raw.githubusercontent.com/chaiNNer-org/spandrel/main/LICENSE'),
    'tokenizers-license': ('c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4',
                           'https://raw.githubusercontent.com/huggingface/tokenizers/v0.23.3/LICENSE'),
    'trampoline-license': ('bfdab78149bf5835ef75f40f2d418b1b251c1804d7c3e87f88e977730be8b290',
                           'https://gitlab.com/ferreum/trampoline/-/raw/master/LICENSE'),
    'OpenRAIL.md': ('19b6998b569b53ac1fc2158a8a3202c8699a9a4605b47075715d9c96be7fb6d0',
                    'https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/raw/462165984030d82259a11f4367a4eed129e94a7b/LICENSE.md'),
    'BiRefNet-LICENSE': ('92a7089e0915fc32bc40067560b398f1e6a7a5958abd7d04eda393629a5acefb',
                         'https://raw.githubusercontent.com/ZhengPeng7/BiRefNet/main/LICENSE'),
    'CTranslate2-LICENSE': ('54aa79d9fe3c09e67a16dcd95b9e88676405a6ec174efda31036983cf7672ecb',
                            'https://raw.githubusercontent.com/OpenNMT/CTranslate2/v4.9.5/LICENSE'),
    'SentencePiece-LICENSE': ('cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
                              'https://raw.githubusercontent.com/google/sentencepiece/master/LICENSE'),
    'CC-BY.txt': ('9ba9550ad48438d0836ddab3da480b3b69ffa0aac7b7878b5a0039e7ab429411',
                  'https://creativecommons.org/licenses/by/4.0/legalcode.txt'),
    'argos-license': ('f90866ab74c1b756cc6f7420aed109f598320c9b660aeadbcec6458d0c1a4e1f',
                      'https://raw.githubusercontent.com/argosopentech/argos-translate/master/LICENSE'),
    'CUDA-EULA.html': ('f8babe932f92aa7a25dd560b22d13c0d30c48b280b918eccc62ddb836142cabe',
                       'https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html'),
    'cuDNN-LICENSE.txt': ('4fce5a3b1ecaf4d7d202478e969e4563c7220db2718a76067e286c0202e1195f',
                          'https://developer.download.nvidia.com/compute/cudnn/redist/cudnn/LICENSE.txt'),
    'frontend-license': ('3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986',
                         'https://raw.githubusercontent.com/Comfy-Org/ComfyUI_frontend/v1.62.3/LICENSE'),
}
INPUTS.update(NOTICES)
SOURCES = {
    'ffmpeg-9.0.2.tar.xz': ('8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e',
                            'https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz'),
    'PyAV-source.zip': ('c5c46e5b8ec57b26990be7a42a7f41ed1c0c6263b672b2edbe73d916153a0e16',
                        'https://codeload.github.com/PyAV-Org/PyAV/zip/refs/tags/v19.0.2'),
    'PyOpenGL.tar.gz': ('c4a02d6866b54eb119c8e9b3fb04fa835a95ab802dd96607ab4cdb0012df8335',
                       'https://files.pythonhosted.org/packages/6f/16/912b7225d56284859cd9a672827f18be43f8012f8b7b932bc4bd959a298e/pyopengl-3.1.10.tar.gz'),
}
for repo, tag, digest in [
    ('comfy-aimdo', 'v0.6.2', '36ae653c73514a7be175918dbcf598de2aaf95959a5b9be0db43b5fcc2e089bd'),
    ('ComfyUI', 'v0.50.0', '914b7c513f268050f540cf42cd169aa4a67b2d26dad61ed0cbdb1547f0c2ba85'),
    ('ComfyUI_frontend', 'v1.62.3', '71364779a47cfaeeb2875e10bc96f86bdf9f421e6022f9f2cf6c31ca6ec07347'),
]:
    SOURCES[repo+'-source.zip'] = digest, f'https://codeload.github.com/Comfy-Org/{repo}/zip/refs/tags/{tag}'
INPUTS.update(SOURCES)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def checked(name, path=None):
    path = path or CACHE/name
    if path.resolve() != path.absolute() or sha(path) != INPUTS[name][0]:
        raise ValueError('来源或 SHA-256 不匹配 ' + name)
    return path
