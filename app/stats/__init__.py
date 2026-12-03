"""冰川空间统计模块。所有面积基于真实投影/像元面积，禁止像元数×固定值。"""
from .area import area_stats, zonal_stats

__all__ = ["area_stats", "zonal_stats"]
