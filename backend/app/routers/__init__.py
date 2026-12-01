"""业务路由汇总。

核销工作台路由（/api/pour-inspection/...）含多段路径，必须先于通用资源路由注册：
通用路由的 ``/api/{module}/{entry_id}`` 会以 int 校验承接第二段，先注册可避免
自定义接口被动态路径截获。
"""
from __future__ import annotations

from app.routers import pour_inspection, resource

ROUTERS = [pour_inspection, resource]
