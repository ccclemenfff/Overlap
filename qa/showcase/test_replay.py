from dataclasses import replace
from datetime import timedelta
from unittest import TestCase

from .replay import AS_OF, END, Choice, Slot, compare, dinner, discover_group, run


class GymShowcaseTests(TestCase):
    def test_six_accounts_and_two_revocations(self):
        result = run()
        self.assertEqual(result["与阿沅的对照"], {
            "小禾": "可提出点头邀请", "青苗": "本人要独练", "小简": "原时段不相交",
            "阿临": "不同校区", "小辛": "同校不同馆"})
        self.assertEqual(result["仅后台的首次交集"], ("2026-12-08", "17:55", "18:15"))
        self.assertEqual(result["仅后台的晚饭交集"]["日期及时段"], ("2026-12-08", "18:50", "18:55"))
        self.assertEqual(result["仅撤回食堂去处后"]["食堂卡片措辞"], {})
        self.assertEqual(result["仅撤回食堂去处后"]["健身房"], "可提出点头邀请")
        self.assertEqual(result["阿沅暂停本轮介绍后"], "缺本次互动意愿或边界")
        self.assertEqual(result["撤回阿沅时段后"], "缺获准场所或时段")
        cards = result["双方的QA卡片预览"]
        self.assertNotEqual(cards["阿沅"], cards["小禾"])
        for private in ("雾桐", "一号健身房", "17:", "18:", "北食堂", "打包", "堂食", "早餐", "同学"):
            self.assertNotIn(private, str(cards.values()))
        self.assertEqual(result["正式卡"], 0)

    def test_weekday_endpoints_scope_and_arbitrary_ids(self):
        def slot(text):
            return Slot.from_statement("我原计划" + text + " 在场。")

        left = Choice("甲校区", "乙馆", slot("每周二 08:00–09:00"), True, False, False)
        right = replace(left, slot=slot("每周二 08:50–09:30"))
        pairs = discover_group({"random-9": right, "unrelated-47": left}, AS_OF)
        self.assertEqual(list(pairs.values()), [("可提出点头邀请", ("2026-12-08", "08:50", "09:00"))])
        for other in ("每周三 08:50–09:30", "每周二 09:00–09:30"):
            self.assertEqual(compare(left, replace(right, slot=slot(other)), AS_OF), ("原时段不相交", None))
        self.assertIsNone(compare(left, right, END + timedelta(days=1))[1])
        lunch = replace(left, meal_place=("甲校区", "南食堂"), meal_slot=slot("每周二 12:10–12:30"))
        later = replace(right, meal_place=lunch.meal_place, meal_slot=slot("每周二 12:30–12:50"))
        self.assertEqual(dinner(lunch, later, AS_OF), ("仅同一生活圈，未证实会同时在", None))
