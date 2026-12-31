from datetime import timedelta

from homeassistant.components.todo import (
    TodoItem,
    TodoListEntity,
)
from homeassistant.components.todo import TodoItemStatus as Z
from homeassistant.components.todo import TodoListEntityFeature as F
from homeassistant.util import dt as dt_util

from . import Fake, setup


def due(days=None, hour=None):
    if days is None:
        return None
    date = dt_util.now().date() + timedelta(days=days)
    if hour is None:
        return date
    return dt_util.start_of_local_day(date) + timedelta(hours=hour)


class D(Fake, TodoListEntity):
    _attr_supported_features = (
        F.CREATE_TODO_ITEM | F.UPDATE_TODO_ITEM | F.DELETE_TODO_ITEM
    )

    def load(s):
        # Each may be due some days from today, at some hour.
        left = s.e.get("items", [["Bread"], ["Coffee"], ["Bananas"]])
        s._attr_todo_items = [
            TodoItem(summary=n, uid=n, status=Z.NEEDS_ACTION, due=due(*when))
            for n, *when in left
        ] + [
            TodoItem(summary=n, uid=n, status=Z.COMPLETED) for n in s.e.get("done", [])
        ]

    async def async_create_todo_item(s, item):
        s._attr_todo_items = [
            *s._attr_todo_items,
            TodoItem(summary=item.summary, uid=item.summary, status=Z.NEEDS_ACTION),
        ]
        s.done()

    async def async_update_todo_item(s, item):
        s._attr_todo_items = [
            item if x.uid == item.uid else x for x in s._attr_todo_items
        ]
        s.done()


async_setup_platform = setup(D, "todo")
