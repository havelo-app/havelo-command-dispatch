"""A made-up weather service. "features" in exposed.json sets its kinds of forecast."""

from datetime import timedelta

from homeassistant.components.weather import WeatherEntity
from homeassistant.const import UnitOfSpeed, UnitOfTemperature
from homeassistant.util import dt as dt_util

from . import Fake, setup

# condition, high, low in °F, chance of rain. Today first.
DAYS = [
    ("partlycloudy", 74, 58, 10),
    ("rainy", 66, 55, 80),
    ("cloudy", 62, 50, 40),
    ("sunny", 60, 41, 0),
    ("snowy", 31, 20, 70),
    ("windy", 50, 35, 5),
    ("sunny", 55, 38, 0),
]


class W(Fake, WeatherEntity):
    _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_native_wind_speed_unit = UnitOfSpeed.MILES_PER_HOUR

    def load(s):
        s._attr_condition = s.e["state"]
        s._attr_native_temperature = 70
        s._attr_native_wind_speed = 9
        s._attr_humidity = 60
        s._attr_supported_features = int(s.e["attrs"]["features"])

    def one(s, at, c, p, **k):
        return {
            "datetime": at.isoformat(),
            "condition": c,
            "precipitation_probability": p,
            "native_wind_speed": 12,
            **k,
        }

    def day(s, n):
        return dt_util.start_of_local_day(dt_util.now().date() + timedelta(days=n))

    async def async_forecast_daily(s):
        return [
            s.one(s.day(n), c, p, native_temperature=h, native_templow=l)
            for n, (c, h, l, p) in enumerate(DAYS)
        ]

    async def async_forecast_twice_daily(s):
        return [
            s.one(
                s.day(n) + timedelta(hours=at),
                c,
                p,
                native_temperature=t,
                is_daytime=at == 6,
            )
            for n, (c, h, l, p) in enumerate(DAYS)
            for at, t in ((6, h), (18, l))
            if s.day(n) + timedelta(hours=at + 12) > dt_util.now()
        ]

    async def async_forecast_hourly(s):
        out = []
        for n in (0, 1):
            c, h, l, p = DAYS[n]
            for hour in range(24):
                at = s.day(n) + timedelta(hours=hour)
                wet = c != "rainy" or 14 <= hour < 18
                if at + timedelta(hours=1) > dt_util.now():
                    out.append(
                        s.one(
                            at,
                            c if wet else "cloudy",
                            p if wet else 5,
                            native_temperature=round(
                                l + (h - l) * (1 - abs(hour - 15) / 15)
                            ),
                        )
                    )
        return out


async_setup_platform = setup(W, "weather")
