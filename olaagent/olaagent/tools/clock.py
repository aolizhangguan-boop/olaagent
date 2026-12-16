# -*- coding: utf-8 -*-
"""时间工具：告诉智能体现在几点，不要瞎猜。"""
from datetime import datetime


def tool_get_current_time(args):
    now = datetime.now()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    return now.strftime("%Y-%m-%d %H:%M:%S") + " " + weekdays[now.weekday()]
