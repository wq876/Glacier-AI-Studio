# -*- coding: utf-8 -*-
"""手动勾选 GEE 影像的基线过滤与覆盖校验。

使用轻量 fake 对象验证业务行为，不访问真实 GEE：
1. PROCESSING_BASELINE=05.00 必须过滤；
2. 全部选中影像被过滤后必须明确报错；
3. 选中影像并集未覆盖 ROI 时必须明确报错。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _Value:
    def __init__(self, value):
        self.value = value

    def getInfo(self):
        return self.value


class _Geometry:
    def __init__(self, collection):
        self.collection = collection

    def contains(self, roi, margin):
        return _Value(self.collection.covers)


class _Filter:
    def __init__(self, kind, args):
        self.kind = kind
        self.args = args

    @staticmethod
    def neq(name, value):
        return _Filter("neq", (name, value))


class _Collection:
    bad_baselines = {"bad"}
    covers = True

    def __init__(self, images):
        self.images = list(images)

    def filter(self, flt):
        assert flt.kind == "neq"
        name, value = flt.args
        assert (name, value) == ("PROCESSING_BASELINE", "05.00")
        kept = [x for x in self.images if x.name not in self.bad_baselines]
        out = _Collection(kept)
        out.covers = self.covers
        return out

    def size(self):
        return _Value(len(self.images))

    def geometry(self):
        return _Geometry(self)


class _Image:
    def __init__(self, asset_id):
        self.asset_id = asset_id
        self.name = asset_id.rsplit("/", 1)[-1]


class _EE:
    Filter = _Filter

    @staticmethod
    def ErrorMargin(value):
        return value

    @staticmethod
    def Image(asset_id):
        return _Image(asset_id)

    @staticmethod
    def ImageCollection(images):
        return _Collection(images)


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  -> " + detail) if detail else ""))
    if not ok:
        raise AssertionError(name)


def expect_error(name, fn, contains):
    try:
        fn()
    except ValueError as e:
        check(name, contains in str(e), str(e))
    else:
        check(name, False, "未抛出 ValueError")


def test_ui_baseline_disabled():
    import time
    from ui_test import BASE, CDP

    c = CDP()
    try:
        c.launch("about:blank")
        c.goto(BASE + "/workbench.html")
        for _ in range(30):
            time.sleep(1)
            if c.eval("typeof windowDateRanges === 'function'"):
                break
        c.eval("""(()=>{
          state.current={id:9,bounds:[80.05,42.13,80.10,42.18],res:0.00009,band_count:8};
          state.bbox=[80.06,42.14,80.08,42.16];
          const orig=window.fetch.bind(window);
          window.fetch=function(u,o){
            if(String(u)==='/api/gee/search'){
              return Promise.resolve(new Response(JSON.stringify({
                ok:true,total:2,returned:2,items:[
                  {system_index:'bad',date:'2025-07-01',cloud:1,baseline:'05.00'},
                  {system_index:'good',date:'2025-07-02',cloud:2,baseline:'05.11'}
                ]
              }),{status:200,headers:{'Content-Type':'application/json'}}));
            }
            return orig(u,o);
          };
          document.getElementById('btnGeeSearch').click();
        })()""")
        time.sleep(1)
        check("异常基线选项在界面禁用",
              c.eval("document.querySelectorAll('.gee-pick')[0].disabled") is True)
        check("正常基线选项仍可选择",
              c.eval("document.querySelectorAll('.gee-pick')[1].disabled") is False)
    finally:
        c.close()


def main():
    from app import gee_fusion as G

    old_ee = G.ee
    G.ee = _EE
    try:
        _Collection.covers = True
        col, info = G._build_manual_collection(_EE, ["good-1", "bad"], object())
        check("异常基线 05.00 被过滤", len(col.images) == 1,
              f"remaining={len(col.images)}")
        check("保留影像数与过滤数可追溯",
              info["n"] == 1 and info["excluded_baseline"] == 1, str(info))

        expect_error(
            "全部为异常基线时明确拒绝",
            lambda: G._build_manual_collection(_EE, ["bad"], object()),
            "05.00",
        )

        _Collection.covers = False
        expect_error(
            "选中影像未完整覆盖 ROI 时明确拒绝",
            lambda: G._build_manual_collection(_EE, ["good-1"], object()),
            "覆盖",
        )
    finally:
        G.ee = old_ee

    test_ui_baseline_disabled()

    print("\n手动 GEE 影像选择校验通过")


if __name__ == "__main__":
    main()
