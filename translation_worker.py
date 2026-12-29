"""Short-lived, local CPU inference. Only JSON on stdin/stdout, no network or logs."""
import json
from pathlib import Path
import sys


def infer(segments):
    import ctranslate2
    import sentencepiece

    base = Path(__file__).resolve().parent / '.firefly-translation' / 'zh_en'
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(base / 'sentencepiece.model'))
    translator = ctranslate2.Translator(str(base / 'model'), device='cpu', compute_type='int8',
                                        inter_threads=1, intra_threads=2)
    tokens = tokenizer.encode(segments, out_type=str)
    if any(len(row) > 256 for row in tokens):
        raise ValueError
    results = translator.translate_batch(tokens, beam_size=4, max_batch_size=16, max_input_length=256,
                                          max_decoding_length=256, repetition_penalty=1.1)
    output = []
    for result in results:
        words = result.hypotheses[0]
        if len(words) >= 256:
            raise ValueError
        # Argos uses a shared model vocabulary with pieces absent from the source tokenizer.
        output.append(''.join(words).replace('▁', ' ').strip())
    return output


if __name__ == '__main__':
    try:
        items = json.loads(sys.stdin.buffer.read(65536))
        if (not isinstance(items, list) or not 1 <= len(items) <= 128 or
                any(not isinstance(item, str) or len(item) > 192 for item in items)):
            raise ValueError
        sys.stdout.buffer.write(json.dumps(infer(items)).encode('ascii'))
    except Exception:
        sys.exit(1)
