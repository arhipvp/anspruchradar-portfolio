"""Editorial eligibility is distinct from the still-closed public indexing gate."""

from xml.etree.ElementTree import Element, SubElement, tostring

from django.conf import settings
from django.db import DatabaseError
from django.http import HttpResponse


def company_cases(company):
    from .public_api import cases

    return cases().filter(
        current_revision__catalogue_snapshot__companies__contains=[{"id": str(company.pk)}]
    )


def company_eligible(company):
    return bool(
        company.editorial_saved_at
        and company.indexing_approved
        and company.description_de.strip()
        and company.description_en.strip()
        and company_cases(company).filter(current_revision__indexing_approved=True).exists()
    )


def company_modified(company):
    dates = [company.editorial_saved_at]
    dates += list(company_cases(company).values_list("public_updated_at", flat=True))
    return max(value for value in dates if value is not None)


def candidate_entries():
    from .public_api import cases, companies

    entries = []
    for case in cases().filter(current_revision__indexing_approved=True).order_by("id"):
        for locale, leaf in (("de", "faelle"), ("en", "cases")):
            entries.append(
                (f"/{locale}/{leaf}/{getattr(case, 'slug_' + locale)}/", case.public_updated_at)
            )
    for company in companies().filter(indexing_approved=True).order_by("id"):
        if company_eligible(company):
            for locale, leaf in (("de", "unternehmen"), ("en", "companies")):
                entries.append(
                    (
                        f"/{locale}/{leaf}/{getattr(company, 'slug_' + locale)}/",
                        company_modified(company),
                    )
                )
    if entries:
        modified = max(value for _, value in entries)
        entries = [("/de/", modified), ("/en/", modified)] + entries
    return entries


def sitemap(request):
    root = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    try:
        if settings.PUBLIC_INDEXING_ENABLED:
            for path, modified in candidate_entries():
                row = SubElement(root, "url")
                SubElement(row, "loc").text = settings.PUBLIC_ORIGIN.rstrip("/") + path
                SubElement(row, "lastmod").text = modified.isoformat()
    except DatabaseError:
        return HttpResponse(
            "Sitemap temporarily unavailable", status=503, content_type="text/plain"
        )
    response = HttpResponse(
        tostring(root, encoding="utf-8", xml_declaration=True),
        content_type="application/xml; charset=utf-8",
    )
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Cache-Control"] = "no-store"
    return response
