from allauth.account.decorators import secure_admin_login
from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles.views import serve
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from apps.catalogue.public_api import CaseDetail, CaseList, CompanyDetail, CompanyList
from apps.catalogue.seo import sitemap
from apps.checks.api import CheckView
from apps.checks.discovery_api import DiscoveryHandoffView, DiscoveryOptionsView, DiscoveryView
from apps.core.views import LiveView, OperationsView, ReadyView
from apps.editorial_signals.api import EditorialSignals
from apps.measurement.api import AnalyticsConsent, AnalyticsEvents

urlpatterns = [
    path("api/v1/analytics/consent/", AnalyticsConsent.as_view(), name="analytics-consent"),
    path("api/v1/analytics/events/", AnalyticsEvents.as_view(), name="analytics-events"),
    path("sitemap.xml", sitemap, name="sitemap"),
    path("api/v1/editorial-signals/", EditorialSignals.as_view(), name="editorial-signals"),
    path("health/live/", LiveView.as_view(), name="health-live"),
    path("health/ready/", ReadyView.as_view(), name="health-ready"),
    path("health/operations/", OperationsView.as_view(), name="health-operations"),
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/v1/discovery/", DiscoveryView.as_view(), name="discovery"),
    path("api/v1/discovery/options/", DiscoveryOptionsView.as_view(), name="discovery-options"),
    path("api/v1/discovery/handoff/", DiscoveryHandoffView.as_view(), name="discovery-handoff"),
    path("api/v1/companies/", CompanyList.as_view(), name="companies"),
    path("api/v1/companies/<uuid:id>/", CompanyDetail.as_view(), name="company-detail"),
    path("api/v1/companies/by-slug/<slug:slug>/", CompanyDetail.as_view(), name="company-slug"),
    path("api/v1/cases/", CaseList.as_view(), name="cases"),
    path("api/v1/cases/<uuid:id>/check/", CheckView.as_view(), name="case-check"),
    path("api/v1/cases/<uuid:id>/", CaseDetail.as_view(), name="case-detail"),
    path("api/v1/cases/by-slug/<slug:slug>/", CaseDetail.as_view(), name="case-slug"),
]

if settings.ENABLE_LOCAL_STAFF:
    admin.site.login = secure_admin_login(admin.site.login)
    urlpatterns += [
        path("staff/", admin.site.urls),
    ]
    if not settings.PUBLIC_MODE:
        urlpatterns += [path("static/<path:path>", serve, {"insecure": True})]

if settings.ENABLE_LOCAL_ACCOUNTS:
    from apps.accounts.api import (
        Preferences,
        SavedChecks,
        SavedDetail,
        SavedRecheck,
        WatchDetail,
        Watches,
    )
    from apps.notifications.api import EmailUnsubscribe, NotificationDetail, Notifications
    from apps.privacy.api import AccountClose, AccountExport

    urlpatterns += [path("_allauth/", include("allauth.headless.urls"))]
    urlpatterns += [
        path("api/v1/account/export/", AccountExport.as_view(), name="account-export"),
        path("api/v1/account/close/", AccountClose.as_view(), name="account-close"),
        path("api/v1/notifications/", Notifications.as_view(), name="notifications"),
        path(
            "api/v1/notifications/<uuid:pk>/",
            NotificationDetail.as_view(),
            name="notification-detail",
        ),
        path("api/v1/email-unsubscribe/", EmailUnsubscribe.as_view(), name="email-unsubscribe"),
        path("api/v1/preferences/", Preferences.as_view(), name="preferences"),
        path("api/v1/watches/", Watches.as_view(), name="watches"),
        path("api/v1/watches/<uuid:company_id>/", WatchDetail.as_view(), name="watch-detail"),
        path("api/v1/saved-checks/", SavedChecks.as_view(), name="saved-checks"),
        path("api/v1/saved-checks/<uuid:pk>/", SavedDetail.as_view(), name="saved-detail"),
        path(
            "api/v1/saved-checks/<uuid:pk>/recheck/", SavedRecheck.as_view(), name="saved-recheck"
        ),
    ]
