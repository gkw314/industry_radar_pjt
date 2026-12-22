from django.urls import path

from .views import MemberAnalysisView, MemberRecommendationView
from .dart_comparison_views import DartStrategyView, SavedComparisonDetail, SavedComparisonList
from .industry_strategy_views import IndustryStrategyView

app_name = 'benchmark'
urlpatterns = [
    path('strategy/', DartStrategyView.as_view(), name='dart-strategy'),
    path('industry-strategy/', IndustryStrategyView.as_view(), name='industry-strategy'),
    path('me/reports/', SavedComparisonList.as_view(), name='saved-comparison-list'),
    path('me/reports/<int:pk>/', SavedComparisonDetail.as_view(), name='saved-comparison-detail'),
    path('me/analysis/', MemberAnalysisView.as_view(), name='member-analysis'),
    path('me/recommendations/', MemberRecommendationView.as_view(), name='member-recommendations'),
]
