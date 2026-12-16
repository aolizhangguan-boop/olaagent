# -*- coding: utf-8 -*-
"""天气查询插件：Open-Meteo 免费接口，无需 Key。"""
import json
import urllib.parse
import urllib.request

TOOLS = [{
    "name": "weather_query",
    "description": "查询城市实时天气与未来3天预报",
    "parameters": {"type": "object",
                   "properties": {"city": {"type": "string", "description": "城市名，如 北京"}},
                   "required": ["city"]},
}]

CODES = {0: "晴", 1: "多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
         51: "毛毛雨", 53: "毛毛雨", 55: "毛毛雨", 56: "冻雨", 57: "冻雨",
         61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
         71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
         80: "阵雨", 81: "阵雨", 82: "暴雨", 85: "阵雪", 86: "阵雪",
         95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "雷阵雨伴冰雹"}


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "OlaAgent/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def weather_query(args, ctx):
    city = str(args.get("city", "")).strip()
    if not city:
        return "请告诉我要查哪个城市的天气。"
    try:
        geo = _get("https://geocoding-api.open-meteo.com/v1/search?name=%s"
                   "&count=1&language=zh&format=json" % urllib.parse.quote(city))
        results = geo.get("results") or []
        if not results:
            return "没找到城市「%s」，换个写法试试（比如加上市/区）。" % city
        place = results[0]
        fc = _get("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
                  "&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
                  "weather_code,wind_speed_10m"
                  "&daily=weather_code,temperature_2m_max,temperature_2m_min,"
                  "precipitation_probability_max&timezone=auto&forecast_days=3"
                  % (place["latitude"], place["longitude"]))
    except Exception as e:
        return "天气查询失败（可能是网络问题）：%s" % e
    cur = fc.get("current", {})
    lines = ["%s%s 现在：%s，%.0f°C（体感 %.0f°C），湿度 %s%%，风速 %.0f km/h" % (
        place.get("name", city),
        ("（%s）" % place["admin1"]) if place.get("admin1") else "",
        CODES.get(cur.get("weather_code"), "未知天气"),
        cur.get("temperature_2m", 0), cur.get("apparent_temperature", 0),
        cur.get("relative_humidity_2m", "?"), cur.get("wind_speed_10m", 0))]
    daily = fc.get("daily", {})
    for i, day in enumerate(daily.get("time", [])):
        lines.append("%s：%s，%.0f~%.0f°C，降水概率 %s%%" % (
            day, CODES.get(daily["weather_code"][i], "未知"),
            daily["temperature_2m_min"][i], daily["temperature_2m_max"][i],
            daily["precipitation_probability_max"][i]))
    return "\n".join(lines)


def call_tool(name, args, ctx):
    if name == "weather_query":
        return weather_query(args, ctx)
    return "未知工具：%s" % name
