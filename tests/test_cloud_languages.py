"""The language codes: the Scribe table against the providers' lists, and one code a language."""

import re

import pytest
from support import RESULT, fake_whisper

from media_transcribe import cli, cloud, pipeline

GROK = "openrouter/x-ai/grok-stt-2.0"

# "MAI-Transcribe supported languages", column 2.5, as printed (read 2026-12-27):
# https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support
MAI = (
    "af ar as az bg bn bs ca cs cy da de el en es et fa fi fil fr gl gu he hi hr hu hy id is "
    "it ja jv kk kn ko lt lv mk ml mr ms my nb ne nl or pa pl pt ro ru sk sl sr sv sw ta te "
    "th tr uk ur vi yue zh"
)
# "Scribe v3 and Scribe v2 support 90+ languages, including:", as printed (read 2026-12-27):
# https://elevenlabs.io/docs/capabilities/speech-to-text
SCRIBE = (
    "Afrikaans (afr), Amharic (amh), Arabic (ara), Armenian (hye), Assamese (asm), Asturian "
    "(ast), Azerbaijani (aze), Belarusian (bel), Bengali (ben), Bosnian (bos), Bulgarian "
    "(bul), Burmese (mya), Cantonese (yue), Catalan (cat), Cebuano (ceb), Chichewa (nya), "
    "Croatian (hrv), Czech (ces), Danish (dan), Dutch (nld), English (eng), Estonian (est), "
    "Filipino (fil), Finnish (fin), French (fra), Fulah (ful), Galician (glg), Ganda (lug), "
    "Georgian (kat), German (deu), Greek (ell), Gujarati (guj), Hausa (hau), Hebrew (heb), "
    "Hindi (hin), Hungarian (hun), Icelandic (isl), Igbo (ibo), Indonesian (ind), Irish "
    "(gle), Italian (ita), Japanese (jpn), Javanese (jav), Kabuverdianu (kea), Kannada (kan), "
    "Kazakh (kaz), Khmer (khm), Korean (kor), Kurdish (kur), Kyrgyz (kir), Lao (lao), Latvian "
    "(lav), Lingala (lin), Lithuanian (lit), Luo (luo), Luxembourgish (ltz), Macedonian "
    "(mkd), Malay (msa), Malayalam (mal), Maltese (mlt), Mandarin Chinese (zho), Māori (mri), "
    "Marathi (mar), Mongolian (mon), Nepali (nep), Northern Sotho (nso), Norwegian (nor), "
    "Occitan (oci), Odia (ori), Pashto (pus), Persian (fas), Polish (pol), Portuguese (por), "
    "Punjabi (pan), Romanian (ron), Russian (rus), Serbian (srp), Shona (sna), Sindhi (snd), "
    "Sinhala (sin), Slovak (slk), Slovenian (slv), Somali (som), Spanish (spa), Swahili "
    "(swa), Swedish (swe), Tamil (tam), Tajik (tgk), Telugu (tel), Thai (tha), Turkish (tur), "
    "Ukrainian (ukr), Umbundu (umb), Urdu (urd), Uzbek (uzb), Vietnamese (vie), Welsh (cym), "
    "Wolof (wol), Xhosa (xho) and Zulu (zul)"
)
# ISO 639-3 and ISO 639-1, for Scribe's languages that have both.
ISO_639 = (
    "afr af, amh am, ara ar, hye hy, asm as, aze az, bel be, ben bn, bos bs, bul bg, mya my, "
    "cat ca, nya ny, hrv hr, ces cs, dan da, nld nl, eng en, est et, fin fi, fra fr, ful ff, "
    "glg gl, lug lg, kat ka, deu de, ell el, guj gu, hau ha, heb he, hin hi, hun hu, isl is, "
    "ibo ig, ind id, gle ga, ita it, jpn ja, jav jv, kan kn, kaz kk, khm km, kor ko, kur ku, "
    "kir ky, lao lo, lav lv, lin ln, lit lt, ltz lb, mkd mk, msa ms, mal ml, mlt mt, zho zh, "
    "mri mi, mar mr, mon mn, nep ne, nor no, oci oc, ori or, pus ps, fas fa, pol pl, por pt, "
    "pan pa, ron ro, rus ru, srp sr, sna sn, snd sd, sin si, slk sk, slv sl, som so, spa es, "
    "swa sw, swe sv, tam ta, tgk tg, tel te, tha th, tur tr, ukr uk, urd ur, uzb uz, vie vi, "
    "cym cy, wol wo, xho xh, zul zu"
)
TWO_LETTER = dict(pair.split() for pair in ISO_639.split(", "))


def local(tmp_path):
    path = tmp_path / "call.mp3"
    path.write_bytes(b"x")
    return path


def run(tmp_path, model, language):
    pipeline.run(str(local(tmp_path)), tmp_path / "out", model=model, language=language)


def test_the_table_holds_what_scribe_lists_and_mai_does_not_except_norwegian():
    scribe = {TWO_LETTER.get(code, code) for code in re.findall(r"\(([a-z]{3})\)", SCRIBE)}
    # MAI lists Norwegian as `nb` and Scribe as `nor`; it stays on the default model.
    assert set(cloud.LANGUAGE_MODELS) == scribe - set(MAI.split()) - {"no"}
    assert set(cloud.LANGUAGE_MODELS.values()) == {"elevenlabs/scribe-v3"}


@pytest.mark.parametrize("code", ["si", "sin", "SIN"])
def test_sinhala_goes_to_scribe(openrouter, ffmpeg, tmp_path, code):
    run(tmp_path, "openrouter", code)
    assert openrouter.sent()[0]["model"] == "elevenlabs/scribe-v3"


def test_every_listed_code_has_one_canonical_code():
    listed = re.findall(r"\(([a-z]{3})\)", SCRIBE)
    assert set(TWO_LETTER) <= set(listed)
    for code in listed:
        expected = TWO_LETTER.get(code, code)
        assert cloud.canonical_language(code.upper()) == expected
        assert cloud.canonical_language(expected) == expected
    for code in set(MAI.split()) - {"nb"}:
        assert cloud.canonical_language(code) == code


@pytest.mark.parametrize(
    ("first", "second", "code"),
    [
        ("ka", "kat", "ka"),
        ("kat", "ka", "ka"),
        ("geo", "KA", "ka"),
        ("rus", "ru", "ru"),
        ("no", "nor", "no"),
        ("nb", "nn", "no"),
        ("nob", "nno", "no"),
        ("CEB", "ceb", "ceb"),
        ("TLH", "tlh", "tlh"),
    ],
)
def test_two_codes_of_a_language_are_sent_and_stored_as_one_and_paid_once(
    openrouter, ffmpeg, tmp_path, first, second, code
):
    run(tmp_path, "openrouter", first)
    run(tmp_path, "openrouter", second)
    (sent,) = openrouter.sent()
    assert sent["language"] == code
    assert pipeline.list_transcripts()[0].transcript.language == code


def test_a_full_name_takes_either_code_too(openrouter, ffmpeg, tmp_path):
    run(tmp_path, GROK, "eng")
    run(tmp_path, GROK, "en")
    (sent,) = openrouter.sent()
    assert sent["language"] == "en"


def test_a_detected_three_letter_code_is_found_by_the_two_letter_one(openrouter, ffmpeg, tmp_path):
    # Scribe reports the language it detected as `eng`.
    openrouter.answer = {**openrouter.answer, "language": "eng"}
    run(tmp_path, "openrouter", None)
    run(tmp_path, "openrouter", "en")
    assert len(openrouter.requests) == 1
    assert pipeline.list_transcripts()[0].transcript.language == "en"


def test_a_local_run_keeps_the_code_as_it_was_given(monkeypatch, has_ffmpeg, tmp_path):
    asked = []
    answer = {**RESULT, "language": "eng"}
    fake_whisper(monkeypatch, lambda path, **options: asked.append(options) or answer)
    run(tmp_path, "tiny", "ENG")
    assert asked[0]["language"] == "eng"
    assert pipeline.list_transcripts()[0].transcript.language == "eng"


@pytest.mark.parametrize("model", ["openrouter", GROK, "large-v3"])
def test_the_export_hint_names_a_run_that_makes_the_missing_transcript(
    has_ffmpeg, tmp_path, capsys, model
):
    audio = local(tmp_path)
    assert cli.main(["export", str(audio), "-o", str(tmp_path), "-m", model]) == 1
    assert f"`media-transcribe <Source> -m {model}`" in capsys.readouterr().err
