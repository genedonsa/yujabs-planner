import xml.dom.minidom
from pathlib import Path
from planner import nle_export as N


def test_timeline_and_xml(tmp_path):
    src = tmp_path / "IMG_0001.MOV"
    src.write_bytes(b"x")
    pic = tmp_path / "금.jpg"
    pic.write_bytes(b"x")
    clip = tmp_path / "발언.mp4"
    clip.write_bytes(b"x")
    d = {"intervals": [[1.0, 5.0], [7.0, 10.0]], "holds": [[2.0, 3.0]]}
    ins = [{"file": str(pic), "at": 0.5, "dur": 1.0}, {"file": str(clip), "at": 2.0, "dur": 3.0, "hold": True}]
    main, over = N.timeline(d, ins)
    # 첫 구간이 멈춤(완성본 2초) 자리에서 나뉘고, 뒷부분은 3초 밀린다
    assert [round(m["at"], 2) for m in main] == [0.0, 5.0, 7.0]
    assert [(round(m["src_in"], 2), round(m["src_out"], 2)) for m in main] == [(1.0, 3.0), (3.0, 5.0), (7.0, 10.0)]
    x1 = N.fcpxml(src, main, [dict(o) for o in over], 30, "테스트")
    x2 = N.xmeml(src, main, over, 30, "테스트")
    xml.dom.minidom.parseString(x1.split("\n", 2)[2])
    xml.dom.minidom.parseString(x2.split("\n", 2)[2])
    assert x1.count("<asset-clip") == 5 and 'name="발언"' in x1 and x1.index('name="발언"') < x1.index('offset="150/30s"' if False else 'name="촬영본" start="90')
    assert x2.count("<clipitem") == 3 + 3 + 2
