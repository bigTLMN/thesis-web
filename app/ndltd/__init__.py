"""NDLTD 論文開放資料：靜態 SEO 專頁與書目查詢 API。"""

from app.ndltd.pages import register_page_routes
from app.ndltd.query import create_query_router

__all__ = ["register_page_routes", "create_query_router"]
