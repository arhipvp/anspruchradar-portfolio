import unicodedata
import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models
from django.utils import timezone


def normalize_alias(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


class NamedEntity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)

    class Meta:
        abstract = True

    def __str__(self):
        return self.name


class Category(NamedEntity):
    slug = models.SlugField(unique=True)
    name_de = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200)


class LegalEntity(NamedEntity):
    country_code = models.CharField(max_length=2, blank=True, default="")


class Company(NamedEntity):
    indexing_approved = models.BooleanField(default=False)
    normalized_name = models.CharField(max_length=200, default="", editable=False, db_index=True)
    editorial_saved_at = models.DateTimeField(null=True, blank=True, editable=False)
    slug_de = models.SlugField(unique=True)
    slug_en = models.SlugField(unique=True)
    description_de = models.TextField(blank=True)
    description_en = models.TextField(blank=True)
    categories = models.ManyToManyField(Category, blank=True)
    legal_entities = models.ManyToManyField(LegalEntity, blank=True)

    def save(self, *args, **kwargs):
        self.clean()
        self.normalized_name = normalize_alias(self.name)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_name"}
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if not self.name.strip():
            raise ValidationError({"name": "A company name is required."})
        previous = type(self).objects.filter(pk=self.pk).first() if not self._state.adding else None
        if (
            previous
            and previous.editorial_saved_at
            and (
                self.slug_de != previous.slug_de
                or self.slug_en != previous.slug_en
                or not self.editorial_saved_at
            )
        ):
            raise ValidationError("Public company addresses and visibility cannot be reset.")

    def save_from_editor(self, actor):
        permission = "catalogue.add_company" if self._state.adding else "catalogue.change_company"
        if not (actor.is_active and actor.is_staff and actor.has_perm(permission)):
            raise PermissionDenied
        self.editorial_saved_at = timezone.now()
        self.normalized_name = normalize_alias(self.name)
        self.full_clean()
        self.save()


class CompanyAlias(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="aliases")
    name = models.CharField(max_length=200)
    normalized_name = models.CharField(max_length=200, editable=False, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "normalized_name"], name="alias_per_company"
            ),
            models.CheckConstraint(condition=~models.Q(normalized_name=""), name="alias_not_empty"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.normalized_name = normalize_alias(self.name)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_name"}
        return super().save(*args, **kwargs)


class Product(NamedEntity):
    normalized_name = models.CharField(max_length=200, default="", editable=False, db_index=True)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="products")
    legal_entity = models.ForeignKey(LegalEntity, on_delete=models.PROTECT, null=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, null=True, blank=True)
    slug = models.SlugField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "slug"], name="product_per_company")
        ]

    def save(self, *args, **kwargs):
        self.normalized_name = normalize_alias(self.name)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_name"}
        return super().save(*args, **kwargs)
