from homeassistant.components.todo import (
    TodoItem,
    TodoListEntity,
)
from homeassistant.components.todo import TodoItemStatus as Z
from homeassistant.components.todo import TodoListEntityFeature as F

from . import Fake, setup


class D(Fake, TodoListEntity):
    _attr_supported_features = (
        F.CREATE_TODO_ITEM | F.UPDATE_TODO_ITEM | F.DELETE_TODO_ITEM
    )

    def load(s):
        s._attr_todo_items = [
            TodoItem(summary=n, uid=n, status=Z.NEEDS_ACTION)
            for n in ("Bread", "Coffee", "Bananas")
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
