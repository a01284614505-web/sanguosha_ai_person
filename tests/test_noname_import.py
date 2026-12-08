import io
import zipfile
import pytest

from game_engine.noname_import import preview_noname_zip


def archive(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as out:
        for name, text in files.items():
            out.writestr(name, text)
    return stream.getvalue()


def test_static_noname_preview_never_executes_and_requires_translations():
    data = archive({"extension/character.js": '''const character = {
        sample_general: ["female", "shu", 4, ["sample_skill"]],
        missing_general: ["male", "qun", 3, ["missing_skill"]],
        dynamic_general: ["male", "shu", 4, ["sample_skill", makeSkill()]],
    };''', "extension/translate.js": '''const translate = {
        sample_general: "示例将", sample_skill: "示例技", sample_skill_info: "摸一张牌。",
        missing_general: "缺失将", dynamic_general: "动态将",
    };''', "../../ignored.py": "raise Exception()"})
    result = preview_noname_zip(data)
    assert result["skipped"] == 2
    assert result["heroes"][0]["id"] == "custom_sample_general"
    assert result["heroes"][0]["sex"] == "female"
    assert result["heroes"][0]["skills"][0]["implementation_status"] == "data_only"


def test_bad_zip_is_rejected():
    with pytest.raises(ValueError):
        preview_noname_zip(b"not a zip")
