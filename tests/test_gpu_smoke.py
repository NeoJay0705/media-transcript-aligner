import os

import pytest

pytestmark = pytest.mark.gpu

AUDIO = os.environ.get("MTA_TEST_AUDIO")


@pytest.mark.skipif(not AUDIO, reason="MTA_TEST_AUDIO not set")
def test_whisper_and_punctuation_on_gpu():
    import av
    import numpy as np
    import torch
    from deepmultilingualpunctuation import PunctuationModel
    from faster_whisper import WhisperModel, decode_audio

    assert torch.cuda.is_available()

    # Decode only the first 10 s (av resampling handled by faster-whisper).
    samples = decode_audio(AUDIO, sampling_rate=16000)
    assert isinstance(samples, np.ndarray) and av.__version__
    clip = samples[: 10 * 16000]

    model = WhisperModel("large-v3", device="cuda", compute_type="float16")
    segments, _info = model.transcribe(clip, language="en", word_timestamps=True)
    words = [w for seg in segments for w in (seg.words or [])]
    print("TRANSCRIPT:", "".join(w.word for w in words).strip())
    assert len(words) >= 1
    del model

    punct = PunctuationModel()
    param = next(punct.pipe.model.parameters())
    assert param.device.type == "cuda", f"punctuation model on {param.device}"
    result = punct.predict(["hello", "how", "are", "you", "today", "i", "am", "fine"])
    assert len(result) == 8
