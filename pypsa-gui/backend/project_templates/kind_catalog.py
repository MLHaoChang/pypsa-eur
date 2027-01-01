"""Canonical card-kind labels from the shipped project-template catalogues."""

from __future__ import annotations


def kind_for(template_id: str | None, marker: dict | None = None) -> str | None:
    """Return a native template or generic-site kind label, if this catalogue knows it."""
    if not isinstance(template_id, str):
        return None

    from project_templates import eh_site, eh_templates

    metadata = eh_templates.TEMPLATE_META.get(template_id)
    if isinstance(metadata, dict) and isinstance(metadata.get("name"), str):
        return metadata["name"]
    if template_id != eh_site.TEMPLATE_ID:
        return None

    site_type = "other"
    if isinstance(marker, dict) and marker.get("id") == template_id:
        stored_type = marker.get("site_type")
        if isinstance(stored_type, str):
            site_type = stored_type
    entry = eh_site.SITE_TYPE_TEXT.get(site_type, eh_site.SITE_TYPE_TEXT["other"])
    return entry[0]
