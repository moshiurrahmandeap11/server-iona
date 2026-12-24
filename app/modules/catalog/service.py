"""Business logic for the bilingual catalog module."""

from __future__ import annotations

import html
import itertools
import re
import uuid
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.enums import BulkProductAction, ProductSort
from app.modules.catalog.exceptions import (
    CategoryCycleError,
    CategoryHasChildrenError,
    CategoryHasProductsError,
    CategoryNotFoundError,
    CategorySlugExistsError,
    DuplicateSkuError,
    InvalidOptionConfigError,
    InvalidPriceRangeError,
    ProductNotFoundError,
    ProductSlugExistsError,
    ReferencedMediaNotFoundError,
    VariantNotFoundError,
)
from app.modules.catalog.models import (
    Category,
    Product,
    ProductImage,
    ProductOption,
    ProductOptionValue,
    ProductVariant,
    VariantOptionValue,
)
from app.modules.catalog.repository import CatalogRepository
from app.modules.catalog.schemas import (
    CategoryCreate,
    CategoryDetailResponse,
    CategoryReorderRequest,
    CategorySummary,
    CategoryTreeNode,
    CategoryUpdate,
    FilterOptionGroup,
    FilterOptionValue,
    ProductBulkActionResponse,
    ProductCreate,
    ProductDetailResponse,
    ProductFiltersResponse,
    ProductImageInput,
    ProductImageResponse,
    ProductListItem,
    ProductOptionInput,
    ProductOptionResponse,
    ProductOptionValueResponse,
    ProductUpdate,
    ProductVariantResponse,
    ProductVariantUpdate,
    VariantOptionSelection,
    VariantOrderSnapshot,
)
from app.modules.media.cloudinary_client import build_variant_urls
from app.modules.media.models import MediaFile
from app.modules.media.schemas import MediaSummary
from app.modules.media.service import MediaService, register_media_reference_checker
from app.shared.base_model import utc_now
from app.shared.enums import ProductStatus
from app.shared.pagination import Page
from app.shared.slug import slugify

# ---------------------------------------------------------------------------
# Pure helpers (easy to unit test)
# ---------------------------------------------------------------------------

_ALLOWED_HTML_TAGS = frozenset(
    {
        "p",
        "br",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "s",
        "ul",
        "ol",
        "li",
        "h2",
        "h3",
        "h4",
        "blockquote",
        "a",
        "span",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
    }
)
_VOID_HTML_TAGS = frozenset({"br"})
_DROP_CONTENT_TAGS = frozenset(
    {"script", "style", "iframe", "object", "embed", "svg", "math", "form", "template", "noscript"}
)
_ALLOWED_LINK_SCHEMES = frozenset({"http", "https", "mailto", "tel"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x20]+")


def _is_safe_url(raw_url: str) -> bool:
    cleaned = _CONTROL_CHARS_RE.sub("", raw_url).strip()
    if not cleaned:
        return False
    if cleaned.startswith(("/", "#", "./", "../")):
        return True
    parsed = urlparse(cleaned)
    return parsed.scheme.lower() in _ALLOWED_LINK_SCHEMES


class _RichTextSanitizer(HTMLParser):
    """Allowlist HTML parser stripping scripts, event handlers, and unsafe URLs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._drop_stack: list[str] = []
        self._open_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in _DROP_CONTENT_TAGS:
            self._drop_stack.append(lower)
            return
        if self._drop_stack or lower not in _ALLOWED_HTML_TAGS:
            return

        safe_attrs: list[str] = []
        if lower == "a":
            href: str | None = None
            target: str | None = None
            title: str | None = None
            for attr_name, attr_val in attrs:
                name = attr_name.lower()
                if name.startswith("on") or attr_val is None:
                    continue
                if name == "href" and _is_safe_url(attr_val):
                    href = html.escape(attr_val.strip(), quote=True)
                elif name == "target" and attr_val.strip() == "_blank":
                    target = "_blank"
                elif name == "title":
                    title = html.escape(attr_val.strip(), quote=True)
            if href:
                safe_attrs.append(f'href="{href}"')
            if title:
                safe_attrs.append(f'title="{title}"')
            if target:
                safe_attrs.append('target="_blank"')
                safe_attrs.append('rel="noopener noreferrer"')
        else:
            for attr_name, attr_val in attrs:
                name = attr_name.lower()
                if name.startswith("on") or attr_val is None:
                    continue
                if name == "title":
                    safe_attrs.append(f'title="{html.escape(attr_val.strip(), quote=True)}"')
                elif (
                    lower in {"td", "th"}
                    and name in {"colspan", "rowspan"}
                    and attr_val.isdigit()
                ):
                    safe_attrs.append(f'{name}="{attr_val}"')

        attr_str = (" " + " ".join(safe_attrs)) if safe_attrs else ""
        if lower in _VOID_HTML_TAGS:
            self._parts.append(f"<{lower}{attr_str}>")
        else:
            self._parts.append(f"<{lower}{attr_str}>")
            self._open_tags.append(lower)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if self._drop_stack:
            if lower == self._drop_stack[-1]:
                self._drop_stack.pop()
            elif lower in self._drop_stack:
                while self._drop_stack:
                    popped = self._drop_stack.pop()
                    if popped == lower:
                        break
            return
        if (
            lower in _ALLOWED_HTML_TAGS
            and lower not in _VOID_HTML_TAGS
            and lower in self._open_tags
        ):
            while self._open_tags:
                popped = self._open_tags.pop()
                self._parts.append(f"</{popped}>")
                if popped == lower:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_stack:
            return
        self._parts.append(html.escape(data, quote=False))

    def get_html(self) -> str:
        while self._open_tags:
            self._parts.append(f"</{self._open_tags.pop()}>")
        return "".join(self._parts).strip()


def sanitize_rich_text(value: str | None) -> str | None:
    """Sanitize rich-text HTML descriptions, keeping safe formatting tags only."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    parser = _RichTextSanitizer()
    parser.feed(stripped)
    parser.close()
    cleaned = parser.get_html()
    return cleaned or None


def generate_bilingual_slug(
    name: str,
    name_bn: str | None = None,
    *,
    explicit_slug: str | None = None,
    max_length: int = 160,
) -> str:
    """Generate a URL-safe slug preferring ASCII English and falling back to Unicode Bangla."""
    if explicit_slug and explicit_slug.strip():
        ascii_slug = slugify(explicit_slug, allow_unicode=False, max_length=max_length)
        if ascii_slug:
            return ascii_slug
        uni_slug = slugify(explicit_slug, allow_unicode=True, max_length=max_length)
        if uni_slug:
            return uni_slug

    ascii_name = slugify(name, allow_unicode=False, max_length=max_length)
    if ascii_name:
        return ascii_name

    for candidate in (name_bn, name):
        if candidate:
            uni = slugify(candidate, allow_unicode=True, max_length=max_length)
            if uni:
                return uni

    return "item"


def effective_price(variant_price: int | None, product_base_price: int) -> int:
    """Return variant price in poisha, falling back to the product's base_price."""
    return variant_price if variant_price is not None else product_base_price


def effective_compare_at_price(
    variant_compare_at: int | None,
    product_compare_at: int | None,
    variant_price: int | None,
) -> int | None:
    """Return compare-at price consistent with variant pricing fallback."""
    if variant_compare_at is not None:
        return variant_compare_at
    if variant_price is None:
        return product_compare_at
    return None


def available_stock(stock_quantity: int, reserved_quantity: int) -> int:
    """Compute available-to-sell inventory count (never negative)."""
    return max(0, stock_quantity - reserved_quantity)


def build_category_tree(
    categories: Sequence[Category],
    media_map: dict[uuid.UUID, MediaSummary] | None = None,
    *,
    include_inactive: bool = False,
) -> list[CategoryTreeNode]:
    """Build a sorted hierarchical category tree safely handling missing parents or cycles."""
    filtered = [c for c in categories if include_inactive or c.is_active]
    by_id: dict[uuid.UUID, Category] = {c.id: c for c in filtered}
    children_map: dict[uuid.UUID | None, list[Category]] = defaultdict(list)

    for cat in filtered:
        parent_key = cat.parent_id if cat.parent_id in by_id and cat.parent_id != cat.id else None
        children_map[parent_key].append(cat)

    for siblings in children_map.values():
        siblings.sort(key=lambda c: (c.sort_order, c.name.lower()))

    visited: set[uuid.UUID] = set()

    def _build_node(cat: Category) -> CategoryTreeNode:
        visited.add(cat.id)
        image_summary = media_map.get(cat.image_id) if (media_map and cat.image_id) else None
        child_nodes = [
            _build_node(child) for child in children_map.get(cat.id, []) if child.id not in visited
        ]
        return CategoryTreeNode(
            id=cat.id,
            parent_id=cat.parent_id,
            name=cat.name,
            name_bn=cat.name_bn,
            slug=cat.slug,
            description=cat.description,
            description_bn=cat.description_bn,
            image_id=cat.image_id,
            image=image_summary,
            sort_order=cat.sort_order,
            is_active=cat.is_active,
            seo_title=cat.seo_title,
            seo_description=cat.seo_description,
            children=child_nodes,
        )

    roots = [_build_node(cat) for cat in children_map.get(None, []) if cat.id not in visited]
    # Attach any orphaned cycle nodes as top-level nodes so nothing disappears silently.
    for cat in sorted(filtered, key=lambda c: (c.sort_order, c.name.lower())):
        if cat.id not in visited:
            roots.append(_build_node(cat))
    return roots


def collect_descendant_category_ids(
    categories: Sequence[Category],
    root_id: uuid.UUID,
    *,
    active_only: bool = True,
) -> list[uuid.UUID]:
    """Return root_id plus all descendant category IDs using BFS (cycle-safe)."""
    allowed = [c for c in categories if not active_only or c.is_active]
    children_map: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
    for cat in allowed:
        children_map[cat.parent_id].append(cat.id)

    result: list[uuid.UUID] = []
    visited: set[uuid.UUID] = set()
    queue: deque[uuid.UUID] = deque([root_id])
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        result.append(current)
        for child_id in children_map.get(current, []):
            if child_id not in visited:
                queue.append(child_id)
    return result


def _sku_token(value: str, *, max_len: int = 8) -> str:
    ascii_part = re.sub(r"[^A-Z0-9]+", "", value.upper())
    if ascii_part:
        return ascii_part[:max_len]
    # Deterministic short token for non-ASCII (e.g., Bangla-only) values
    return f"V{abs(hash(value)) % 9999:04d}"[:max_len]


def _make_unique_sku(base: str, used: set[str]) -> str:
    cleaned = re.sub(r"[^A-Z0-9-]+", "-", base.upper()).strip("-")[:68] or "IONA-ITEM"
    candidate = cleaned
    counter = 2
    while candidate in used:
        suffix = f"-{counter}"
        candidate = f"{cleaned[: 80 - len(suffix)]}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


CombinationSignature = tuple[tuple[str, str], ...]


def make_combination_signature(pairs: Sequence[tuple[str, str]]) -> CombinationSignature:
    """Create a canonical order-independent signature for an option combination."""
    return tuple(sorted((name.strip().lower(), val.strip().lower()) for name, val in pairs))


@dataclass(frozen=True, slots=True)
class VariantCombinationPlan:
    """Planned variant update or creation produced from option axes."""

    signature: CombinationSignature
    title: str
    position: int
    option_pairs: tuple[tuple[str, str], ...]
    preserved_variant_id: uuid.UUID | None
    sku: str


def compute_variant_combinations(
    *,
    product_slug: str,
    options: Sequence[ProductOptionInput],
    existing_variants_by_signature: dict[CombinationSignature, ProductVariant],
    reserved_skus: set[str],
) -> tuple[list[VariantCombinationPlan], list[ProductVariant]]:
    """Compute Cartesian product of option axes while preserving matching existing variants.

    Returns `(plans, obsolete_variants)`.
    """
    used_skus = {sku.upper() for sku in reserved_skus}
    for var in existing_variants_by_signature.values():
        used_skus.add(var.sku.upper())

    if not options:
        return [], []

    slug_token = _sku_token(product_slug.replace("-", ""), max_len=10)
    axes = [[(opt.name, val.value) for val in opt.values] for opt in options]

    plans: list[VariantCombinationPlan] = []
    matched_ids: set[uuid.UUID] = set()

    for idx, combo in enumerate(itertools.product(*axes)):
        signature = make_combination_signature(combo)
        title = " / ".join(val for _name, val in combo)[:200]
        existing = existing_variants_by_signature.get(signature)
        if existing is not None:
            matched_ids.add(existing.id)
            plans.append(
                VariantCombinationPlan(
                    signature=signature,
                    title=title,
                    position=idx,
                    option_pairs=tuple(combo),
                    preserved_variant_id=existing.id,
                    sku=existing.sku,
                )
            )
        else:
            val_tokens = "-".join(_sku_token(val, max_len=6) for _name, val in combo)
            raw_sku = f"IONA-{slug_token}-{val_tokens}"
            new_sku = _make_unique_sku(raw_sku, used_skus)
            plans.append(
                VariantCombinationPlan(
                    signature=signature,
                    title=title,
                    position=idx,
                    option_pairs=tuple(combo),
                    preserved_variant_id=None,
                    sku=new_sku,
                )
            )

    obsolete = [
        var for var in existing_variants_by_signature.values() if var.id not in matched_ids
    ]
    return plans, obsolete


def _validate_option_axes(options: Sequence[ProductOptionInput]) -> None:
    seen_option_names: set[str] = set()
    for opt in options:
        opt_key = opt.name.strip().lower()
        if not opt_key or opt_key in seen_option_names:
            raise InvalidOptionConfigError(
                f"অপশন '{opt.name}' পুনরাবৃত্ত হয়েছে। প্রতিটি অপশনের নাম অনন্য হতে হবে।"
            )
        seen_option_names.add(opt_key)
        seen_values: set[str] = set()
        for val in opt.values:
            val_key = val.value.strip().lower()
            if not val_key or val_key in seen_values:
                raise InvalidOptionConfigError(
                    f"অপশন '{opt.name}'-এ '{val.value}' ভ্যালুটি পুনরাবৃত্ত হয়েছে।"
                )
            seen_values.add(val_key)


# ---------------------------------------------------------------------------
# Cross-module media reference checker
# ---------------------------------------------------------------------------

_catalog_repo_singleton = CatalogRepository()


async def find_media_reference(session: AsyncSession, media_id: uuid.UUID) -> str | None:
    """Return usage reason if a media file is referenced by any category or product image."""
    return await _catalog_repo_singleton.find_media_reference(session, media_id)


def register_catalog_media_checker() -> None:
    """Idempotently register catalog's media reference checker with the media module."""
    register_media_reference_checker(find_media_reference)


# ---------------------------------------------------------------------------
# CatalogService
# ---------------------------------------------------------------------------


class CatalogService:
    """Application service for categories, products, variants, images, and search."""

    def __init__(
        self,
        *,
        repository: CatalogRepository | None = None,
        media_service: MediaService | None = None,
    ) -> None:
        self.repository = repository or CatalogRepository()
        self.media_service = media_service or MediaService()

    # ------------------------------------------------------------------
    # Slug helpers
    # ------------------------------------------------------------------

    async def _unique_category_slug(
        self,
        session: AsyncSession,
        name: str,
        name_bn: str | None,
        *,
        explicit_slug: str | None = None,
        exclude_id: uuid.UUID | None = None,
    ) -> str:
        base = generate_bilingual_slug(name, name_bn, explicit_slug=explicit_slug, max_length=150)
        if explicit_slug:
            if await self.repository.category_slug_exists(session, base, exclude_id=exclude_id):
                raise CategorySlugExistsError(details={"slug": base})
            return base
        candidate = base
        counter = 2
        while await self.repository.category_slug_exists(
            session, candidate, exclude_id=exclude_id
        ):
            suffix = f"-{counter}"
            candidate = f"{base[: 160 - len(suffix)]}{suffix}"
            counter += 1
        return candidate

    async def _unique_product_slug(
        self,
        session: AsyncSession,
        name: str,
        name_bn: str | None,
        *,
        explicit_slug: str | None = None,
        exclude_id: uuid.UUID | None = None,
    ) -> str:
        base = generate_bilingual_slug(name, name_bn, explicit_slug=explicit_slug, max_length=210)
        if explicit_slug:
            if await self.repository.product_slug_exists(session, base, exclude_id=exclude_id):
                raise ProductSlugExistsError(details={"slug": base})
            return base
        candidate = base
        counter = 2
        while await self.repository.product_slug_exists(session, candidate, exclude_id=exclude_id):
            suffix = f"-{counter}"
            candidate = f"{base[: 220 - len(suffix)]}{suffix}"
            counter += 1
        return candidate

    async def _unique_sku(self, session: AsyncSession, base: str) -> str:
        cleaned = re.sub(r"[^A-Z0-9-]+", "-", base.upper()).strip("-")[:68] or "IONA-ITEM"
        candidate = cleaned
        counter = 2
        while await self.repository.sku_exists(session, candidate):
            suffix = f"-{counter}"
            candidate = f"{cleaned[: 80 - len(suffix)]}{suffix}"
            counter += 1
        return candidate

    async def _load_media_summaries(
        self, session: AsyncSession, media_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, MediaSummary]:
        unique_ids = list({mid for mid in media_ids})
        if not unique_ids:
            return {}
        media_rows: dict[uuid.UUID, MediaFile] = await self.media_service.get_by_ids(
            session, unique_ids
        )
        return {mid: MediaSummary.from_model(row) for mid, row in media_rows.items()}

    def _category_summary(
        self, cat: Category, media_map: dict[uuid.UUID, MediaSummary]
    ) -> CategorySummary:
        return CategorySummary(
            id=cat.id,
            parent_id=cat.parent_id,
            name=cat.name,
            name_bn=cat.name_bn,
            slug=cat.slug,
            sort_order=cat.sort_order,
            is_active=cat.is_active,
            image=media_map.get(cat.image_id) if cat.image_id else None,
        )

    # ------------------------------------------------------------------
    # Public & Admin Categories
    # ------------------------------------------------------------------

    async def get_category_tree(
        self, session: AsyncSession, *, include_inactive: bool = False
    ) -> list[CategoryTreeNode]:
        categories = await self.repository.list_all_categories(
            session, active_only=not include_inactive
        )
        image_ids = [c.image_id for c in categories if c.image_id is not None]
        media_map = await self._load_media_summaries(session, image_ids)
        return build_category_tree(
            categories, media_map, include_inactive=include_inactive
        )

    async def list_categories_flat(
        self, session: AsyncSession, *, include_inactive: bool = True
    ) -> list[CategorySummary]:
        categories = await self.repository.list_all_categories(
            session, active_only=not include_inactive
        )
        image_ids = [c.image_id for c in categories if c.image_id is not None]
        media_map = await self._load_media_summaries(session, image_ids)
        return [self._category_summary(c, media_map) for c in categories]

    async def get_category_by_slug(
        self, session: AsyncSession, slug: str, *, active_only: bool = True
    ) -> CategoryDetailResponse:
        categories = await self.repository.list_all_categories(session, active_only=active_only)
        by_id = {c.id: c for c in categories}
        target = next((c for c in categories if c.slug == slug), None)
        if target is None:
            raise CategoryNotFoundError()

        children = sorted(
            [c for c in categories if c.parent_id == target.id],
            key=lambda c: (c.sort_order, c.name.lower()),
        )
        breadcrumbs: list[Category] = []
        cursor_id = target.parent_id
        seen: set[uuid.UUID] = {target.id}
        while cursor_id and cursor_id in by_id and cursor_id not in seen:
            seen.add(cursor_id)
            parent = by_id[cursor_id]
            breadcrumbs.append(parent)
            cursor_id = parent.parent_id
        breadcrumbs.reverse()

        image_ids = [
            c.image_id for c in [target, *children, *breadcrumbs] if c.image_id is not None
        ]
        media_map = await self._load_media_summaries(session, image_ids)
        return CategoryDetailResponse(
            id=target.id,
            parent_id=target.parent_id,
            name=target.name,
            name_bn=target.name_bn,
            slug=target.slug,
            description=target.description,
            description_bn=target.description_bn,
            image_id=target.image_id,
            image=media_map.get(target.image_id) if target.image_id else None,
            sort_order=target.sort_order,
            is_active=target.is_active,
            seo_title=target.seo_title,
            seo_description=target.seo_description,
            children=[self._category_summary(c, media_map) for c in children],
            breadcrumbs=[self._category_summary(c, media_map) for c in breadcrumbs],
            created_at=target.created_at,
            updated_at=target.updated_at,
        )

    async def create_category(
        self, session: AsyncSession, payload: CategoryCreate
    ) -> CategoryDetailResponse:
        if payload.parent_id is not None:
            parent = await self.repository.get_category_by_id(session, payload.parent_id)
            if parent is None:
                raise CategoryNotFoundError("প্যারেন্ট ক্যাটাগরিটি পাওয়া যায়নি।")
        if payload.image_id is not None:
            media = await self.media_service.get_by_id(session, payload.image_id)
            if media is None:
                raise ReferencedMediaNotFoundError()

        slug = await self._unique_category_slug(
            session, payload.name, payload.name_bn, explicit_slug=payload.slug
        )
        category = Category(
            parent_id=payload.parent_id,
            name=payload.name.strip(),
            name_bn=payload.name_bn.strip(),
            slug=slug,
            description=sanitize_rich_text(payload.description),
            description_bn=sanitize_rich_text(payload.description_bn),
            image_id=payload.image_id,
            sort_order=payload.sort_order,
            is_active=payload.is_active,
            seo_title=payload.seo_title.strip() if payload.seo_title else None,
            seo_description=payload.seo_description.strip() if payload.seo_description else None,
        )
        saved = await self.repository.create_category(session, category)
        await session.commit()
        return await self.get_category_by_slug(session, saved.slug, active_only=False)

    async def update_category(
        self, session: AsyncSession, category_id: uuid.UUID, payload: CategoryUpdate
    ) -> CategoryDetailResponse:
        category = await self.repository.get_category_by_id(session, category_id)
        if category is None:
            raise CategoryNotFoundError()

        data = payload.model_dump(exclude_unset=True)
        if "parent_id" in data and data["parent_id"] is not None:
            new_parent_id: uuid.UUID = data["parent_id"]
            if new_parent_id == category_id:
                raise CategoryCycleError()
            parent = await self.repository.get_category_by_id(session, new_parent_id)
            if parent is None:
                raise CategoryNotFoundError("প্যারেন্ট ক্যাটাগরিটি পাওয়া যায়নি।")
            all_cats = await self.repository.list_all_categories(session, active_only=False)
            descendants = collect_descendant_category_ids(all_cats, category_id, active_only=False)
            if new_parent_id in descendants:
                raise CategoryCycleError()

        if "image_id" in data and data["image_id"] is not None:
            media = await self.media_service.get_by_id(session, data["image_id"])
            if media is None:
                raise ReferencedMediaNotFoundError()

        if "name" in data and data["name"] is not None:
            category.name = data["name"].strip()
        if "name_bn" in data and data["name_bn"] is not None:
            category.name_bn = data["name_bn"].strip()
        if "slug" in data and data["slug"] is not None:
            category.slug = await self._unique_category_slug(
                session,
                category.name,
                category.name_bn,
                explicit_slug=data["slug"],
                exclude_id=category_id,
            )
        if "parent_id" in data:
            category.parent_id = data["parent_id"]
        if "description" in data:
            category.description = sanitize_rich_text(data["description"])
        if "description_bn" in data:
            category.description_bn = sanitize_rich_text(data["description_bn"])
        if "image_id" in data:
            category.image_id = data["image_id"]
        if "sort_order" in data and data["sort_order"] is not None:
            category.sort_order = data["sort_order"]
        if "is_active" in data and data["is_active"] is not None:
            category.is_active = data["is_active"]
        if "seo_title" in data:
            category.seo_title = data["seo_title"].strip() if data["seo_title"] else None
        if "seo_description" in data:
            category.seo_description = (
                data["seo_description"].strip() if data["seo_description"] else None
            )

        category.updated_at = utc_now()
        session.add(category)
        await session.commit()
        return await self.get_category_by_slug(session, category.slug, active_only=False)

    async def reorder_categories(
        self, session: AsyncSession, payload: CategoryReorderRequest
    ) -> list[CategoryTreeNode]:
        all_cats = await self.repository.list_all_categories(session, active_only=False)
        by_id = {c.id: c for c in all_cats}
        # Validate existence and detect cycles before persisting
        proposed_parent: dict[uuid.UUID, uuid.UUID | None] = {c.id: c.parent_id for c in all_cats}
        for item in payload.items:
            if item.id not in by_id:
                raise CategoryNotFoundError(details={"category_id": str(item.id)})
            if item.parent_id is not None and item.parent_id not in by_id:
                raise CategoryNotFoundError(
                    "প্যারেন্ট ক্যাটাগরিটি পাওয়া যায়নি।",
                    details={"parent_id": str(item.parent_id)},
                )
            proposed_parent[item.id] = item.parent_id

        for cat_id in proposed_parent:
            seen: set[uuid.UUID] = set()
            cursor: uuid.UUID | None = cat_id
            while cursor is not None:
                if cursor in seen:
                    raise CategoryCycleError()
                seen.add(cursor)
                cursor = proposed_parent.get(cursor)

        now = utc_now()
        for item in payload.items:
            cat = by_id[item.id]
            cat.parent_id = item.parent_id
            cat.sort_order = item.sort_order
            cat.updated_at = now
            session.add(cat)
        await session.commit()
        return await self.get_category_tree(session, include_inactive=True)

    async def delete_category(self, session: AsyncSession, category_id: uuid.UUID) -> None:
        category = await self.repository.get_category_by_id(session, category_id)
        if category is None:
            raise CategoryNotFoundError()
        if await self.repository.category_has_children(session, category_id):
            raise CategoryHasChildrenError()
        if await self.repository.category_has_products(session, category_id):
            raise CategoryHasProductsError()
        await self.repository.delete_category(session, category)
        await session.commit()

    # ------------------------------------------------------------------
    # Hydration helpers
    # ------------------------------------------------------------------

    async def _hydrate_product_list_items(
        self, session: AsyncSession, products: Sequence[Product]
    ) -> list[ProductListItem]:
        if not products:
            return []
        product_ids = [p.id for p in products]
        category_ids = list({p.category_id for p in products})

        categories_map = await self.repository.get_categories_by_ids(session, category_ids)
        variants = await self.repository.get_variants_for_products(
            session, product_ids, active_only=True
        )
        images = await self.repository.get_images_for_products(session, product_ids)

        media_ids = [img.media_id for img in images] + [
            c.image_id for c in categories_map.values() if c.image_id is not None
        ]
        media_map = await self._load_media_summaries(session, media_ids)

        variants_by_product: dict[uuid.UUID, list[ProductVariant]] = defaultdict(list)
        for var in variants:
            variants_by_product[var.product_id].append(var)

        primary_image_by_product: dict[uuid.UUID, MediaSummary] = {}
        for img in images:
            if img.product_id not in primary_image_by_product and img.media_id in media_map:
                primary_image_by_product[img.product_id] = media_map[img.media_id]

        items: list[ProductListItem] = []
        for prod in products:
            prod_vars = variants_by_product.get(prod.id, [])
            total_avail = sum(
                available_stock(v.stock_quantity, v.reserved_quantity) for v in prod_vars
            )
            has_stock = any(
                available_stock(v.stock_quantity, v.reserved_quantity) > 0 or v.allow_backorder
                for v in prod_vars
            )
            cat = categories_map.get(prod.category_id)
            items.append(
                ProductListItem(
                    id=prod.id,
                    category_id=prod.category_id,
                    category=self._category_summary(cat, media_map) if cat else None,
                    name=prod.name,
                    name_bn=prod.name_bn,
                    slug=prod.slug,
                    short_description=prod.short_description,
                    short_description_bn=prod.short_description_bn,
                    base_price=prod.base_price,
                    compare_at_price=prod.compare_at_price,
                    rating_avg=round(prod.rating_avg, 2),
                    rating_count=prod.rating_count,
                    status=prod.status,
                    is_featured=prod.is_featured,
                    tags=list(prod.tags or []),
                    in_stock=has_stock,
                    total_available_stock=total_avail,
                    primary_image=primary_image_by_product.get(prod.id),
                    published_at=prod.published_at,
                    created_at=prod.created_at,
                    updated_at=prod.updated_at,
                )
            )
        return items

    async def _hydrate_product_detail(
        self,
        session: AsyncSession,
        product: Product,
        *,
        active_variants_only: bool = False,
    ) -> ProductDetailResponse:
        cat = await self.repository.get_category_by_id(session, product.category_id)
        options = await self.repository.get_options_for_product(session, product.id)
        option_ids = [o.id for o in options]
        option_values = await self.repository.get_option_values_for_options(session, option_ids)
        variants = await self.repository.get_variants_for_products(
            session, [product.id], active_only=active_variants_only
        )
        variant_links = await self.repository.get_variant_option_links(
            session, [v.id for v in variants]
        )
        images = await self.repository.get_images_for_products(session, [product.id])

        media_ids = [img.media_id for img in images]
        if cat and cat.image_id:
            media_ids.append(cat.image_id)
        media_map = await self._load_media_summaries(session, media_ids)

        options_by_id = {o.id: o for o in options}
        values_by_id = {v.id: v for v in option_values}
        values_by_option: dict[uuid.UUID, list[ProductOptionValueResponse]] = defaultdict(list)
        for val in option_values:
            values_by_option[val.option_id].append(ProductOptionValueResponse.model_validate(val))

        option_responses = [
            ProductOptionResponse(
                id=opt.id,
                name=opt.name,
                name_bn=opt.name_bn,
                position=opt.position,
                values=values_by_option.get(opt.id, []),
            )
            for opt in options
        ]

        links_by_variant: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        for link in variant_links:
            links_by_variant[link.variant_id].append(link.option_value_id)

        variant_responses: list[ProductVariantResponse] = []
        total_avail = 0
        has_stock = False
        for var in variants:
            val_ids = links_by_variant.get(var.id, [])
            selections: list[VariantOptionSelection] = []
            for vid in val_ids:
                val_obj = values_by_id.get(vid)
                if val_obj is None:
                    continue
                opt_obj = options_by_id.get(val_obj.option_id)
                if opt_obj is None:
                    continue
                selections.append(
                    VariantOptionSelection(
                        option_id=opt_obj.id,
                        option_name=opt_obj.name,
                        option_name_bn=opt_obj.name_bn,
                        value_id=val_obj.id,
                        value=val_obj.value,
                        value_bn=val_obj.value_bn,
                        color_hex=val_obj.color_hex,
                    )
                )
            avail = available_stock(var.stock_quantity, var.reserved_quantity)
            if var.is_active:
                total_avail += avail
                if avail > 0 or var.allow_backorder:
                    has_stock = True
            variant_responses.append(
                ProductVariantResponse(
                    id=var.id,
                    product_id=var.product_id,
                    sku=var.sku,
                    title=var.title,
                    price=var.price,
                    effective_price=effective_price(var.price, product.base_price),
                    compare_at_price=var.compare_at_price,
                    effective_compare_at_price=effective_compare_at_price(
                        var.compare_at_price, product.compare_at_price, var.price
                    ),
                    cost_price=None if active_variants_only else var.cost_price,
                    stock_quantity=var.stock_quantity,
                    reserved_quantity=var.reserved_quantity,
                    available_stock=avail,
                    low_stock_threshold=var.low_stock_threshold,
                    allow_backorder=var.allow_backorder,
                    is_active=var.is_active,
                    position=var.position,
                    option_value_ids=val_ids,
                    option_values=selections,
                )
            )

        image_responses = [
            ProductImageResponse(
                id=img.id,
                product_id=img.product_id,
                variant_id=img.variant_id,
                media_id=img.media_id,
                alt_text=img.alt_text,
                position=img.position,
                media=media_map.get(img.media_id),
            )
            for img in images
        ]

        return ProductDetailResponse(
            id=product.id,
            category_id=product.category_id,
            category=self._category_summary(cat, media_map) if cat else None,
            name=product.name,
            name_bn=product.name_bn,
            slug=product.slug,
            short_description=product.short_description,
            short_description_bn=product.short_description_bn,
            description=product.description,
            description_bn=product.description_bn,
            material=product.material,
            material_bn=product.material_bn,
            care_instructions=product.care_instructions,
            care_instructions_bn=product.care_instructions_bn,
            base_price=product.base_price,
            compare_at_price=product.compare_at_price,
            cost_price=None if active_variants_only else product.cost_price,
            rating_avg=round(product.rating_avg, 2),
            rating_count=product.rating_count,
            status=product.status,
            is_featured=product.is_featured,
            tags=list(product.tags or []),
            weight_grams=product.weight_grams,
            published_at=product.published_at,
            deleted_at=product.deleted_at,
            in_stock=has_stock,
            total_available_stock=total_avail,
            options=option_responses,
            variants=variant_responses,
            images=image_responses,
            created_at=product.created_at,
            updated_at=product.updated_at,
        )

    async def _resolve_category_filter_ids(
        self, session: AsyncSession, category_ref: str | None, *, active_only: bool = True
    ) -> list[uuid.UUID] | None:
        if not category_ref or not category_ref.strip():
            return None
        cleaned = category_ref.strip()
        all_cats = await self.repository.list_all_categories(session, active_only=active_only)
        target: Category | None = None
        try:
            parsed_id = uuid.UUID(cleaned)
            target = next((c for c in all_cats if c.id == parsed_id), None)
        except ValueError:
            target = next((c for c in all_cats if c.slug == cleaned), None)
        if target is None:
            return []
        return collect_descendant_category_ids(all_cats, target.id, active_only=active_only)

    # ------------------------------------------------------------------
    # Public Product Queries
    # ------------------------------------------------------------------

    async def list_public_products(
        self,
        session: AsyncSession,
        *,
        category: str | None = None,
        q: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        size: str | None = None,
        color: str | None = None,
        in_stock: bool | None = None,
        featured: bool | None = None,
        sort: ProductSort = ProductSort.NEWEST,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[ProductListItem]:
        if min_price is not None and max_price is not None and min_price > max_price:
            raise InvalidPriceRangeError()

        category_ids = await self._resolve_category_filter_ids(
            session, category, active_only=True
        )
        offset = (page - 1) * page_size
        products, total = await self.repository.list_products(
            session,
            category_ids=category_ids,
            search=q,
            min_price=min_price,
            max_price=max_price,
            size=size,
            color=color,
            in_stock=in_stock,
            featured=featured,
            active_only=True,
            include_deleted=False,
            sort=sort,
            offset=offset,
            limit=page_size,
        )
        items = await self._hydrate_product_list_items(session, products)
        return Page.create(items=items, total=total, page=page, page_size=page_size)

    async def get_public_filters(
        self, session: AsyncSession, *, category: str | None = None
    ) -> ProductFiltersResponse:
        category_ids = await self._resolve_category_filter_ids(
            session, category, active_only=True
        )
        min_price, max_price = await self.repository.get_price_range(
            session, category_ids=category_ids
        )
        option_rows = await self.repository.get_filter_option_rows(
            session, category_ids=category_ids
        )
        grouped: dict[tuple[str, str], list[FilterOptionValue]] = defaultdict(list)
        for opt_name, opt_name_bn, val, val_bn, color_hex, count in option_rows:
            grouped[(opt_name, opt_name_bn)].append(
                FilterOptionValue(
                    value=val,
                    value_bn=val_bn,
                    color_hex=color_hex,
                    product_count=count,
                )
            )
        option_groups = [
            FilterOptionGroup(name=name, name_bn=name_bn, values=vals)
            for (name, name_bn), vals in grouped.items()
        ]
        categories = await self.list_categories_flat(session, include_inactive=False)
        return ProductFiltersResponse(
            min_price=min_price,
            max_price=max_price,
            options=option_groups,
            categories=categories,
        )

    async def get_public_product_by_slug(
        self, session: AsyncSession, slug: str
    ) -> ProductDetailResponse:
        product = await self.repository.get_product_by_slug(session, slug, active_only=True)
        if product is None:
            raise ProductNotFoundError()
        return await self._hydrate_product_detail(session, product, active_variants_only=True)

    async def get_related_products(
        self, session: AsyncSession, slug: str, *, limit: int = 8
    ) -> list[ProductListItem]:
        product = await self.repository.get_product_by_slug(session, slug, active_only=True)
        if product is None:
            raise ProductNotFoundError()
        all_cats = await self.repository.list_all_categories(session, active_only=True)
        cat_ids = collect_descendant_category_ids(all_cats, product.category_id, active_only=True)
        related = await self.repository.get_related_products(
            session,
            exclude_product_id=product.id,
            category_ids=cat_ids,
            limit=limit,
        )
        if len(related) < limit:
            current_cat = next((c for c in all_cats if c.id == product.category_id), None)
            if current_cat and current_cat.parent_id:
                sibling_ids = collect_descendant_category_ids(
                    all_cats, current_cat.parent_id, active_only=True
                )
                extra_ids = [cid for cid in sibling_ids if cid not in cat_ids]
                if extra_ids:
                    more = await self.repository.get_related_products(
                        session,
                        exclude_product_id=product.id,
                        category_ids=extra_ids,
                        limit=limit - len(related),
                    )
                    existing_ids = {p.id for p in related}
                    related.extend(p for p in more if p.id not in existing_ids)
        return await self._hydrate_product_list_items(session, related)

    # ------------------------------------------------------------------
    # Admin Product CRUD & Operations
    # ------------------------------------------------------------------

    async def list_admin_products(
        self,
        session: AsyncSession,
        *,
        status: ProductStatus | None = None,
        category_id: uuid.UUID | None = None,
        q: str | None = None,
        is_featured: bool | None = None,
        include_deleted: bool = False,
        sort: ProductSort = ProductSort.NEWEST,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[ProductListItem]:
        category_ids = (
            await self._resolve_category_filter_ids(session, str(category_id), active_only=False)
            if category_id is not None
            else None
        )
        offset = (page - 1) * page_size
        products, total = await self.repository.list_products(
            session,
            category_ids=category_ids,
            search=q,
            featured=is_featured,
            status=status,
            active_only=False,
            include_deleted=include_deleted,
            sort=sort,
            offset=offset,
            limit=page_size,
        )
        items = await self._hydrate_product_list_items(session, products)
        return Page.create(items=items, total=total, page=page, page_size=page_size)

    async def get_admin_product_by_id(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> ProductDetailResponse:
        product = await self.repository.get_product_by_id(
            session, product_id, include_deleted=False
        )
        if product is None:
            raise ProductNotFoundError()
        return await self._hydrate_product_detail(session, product, active_variants_only=False)

    async def create_product(
        self, session: AsyncSession, payload: ProductCreate
    ) -> ProductDetailResponse:
        category = await self.repository.get_category_by_id(session, payload.category_id)
        if category is None:
            raise CategoryNotFoundError()

        slug = await self._unique_product_slug(
            session, payload.name, payload.name_bn, explicit_slug=payload.slug
        )
        published_at = utc_now() if payload.status == ProductStatus.ACTIVE else None

        product = Product(
            category_id=payload.category_id,
            name=payload.name.strip(),
            name_bn=payload.name_bn.strip(),
            slug=slug,
            short_description=(
                payload.short_description.strip() if payload.short_description else None
            ),
            short_description_bn=(
                payload.short_description_bn.strip() if payload.short_description_bn else None
            ),
            description=sanitize_rich_text(payload.description),
            description_bn=sanitize_rich_text(payload.description_bn),
            material=payload.material.strip() if payload.material else None,
            material_bn=payload.material_bn.strip() if payload.material_bn else None,
            care_instructions=sanitize_rich_text(payload.care_instructions),
            care_instructions_bn=sanitize_rich_text(payload.care_instructions_bn),
            base_price=payload.base_price,
            compare_at_price=payload.compare_at_price,
            cost_price=payload.cost_price,
            status=payload.status.value,
            is_featured=payload.is_featured,
            tags=list(payload.tags),
            weight_grams=payload.weight_grams,
            published_at=published_at,
        )
        saved = await self.repository.create_product(session, product)

        if payload.sku and payload.sku.strip():
            requested_sku = payload.sku.strip().upper()
            if await self.repository.sku_exists(session, requested_sku):
                raise DuplicateSkuError(details={"sku": requested_sku})
            default_sku = requested_sku
        else:
            default_sku = await self._unique_sku(session, f"IONA-{_sku_token(slug, max_len=12)}")

        default_variant = ProductVariant(
            product_id=saved.id,
            sku=default_sku,
            title="Default",
            price=None,
            compare_at_price=None,
            stock_quantity=payload.initial_stock,
            reserved_quantity=0,
            low_stock_threshold=payload.low_stock_threshold,
            allow_backorder=payload.allow_backorder,
            is_active=True,
            position=0,
        )
        session.add(default_variant)
        await session.commit()
        return await self._hydrate_product_detail(session, saved, active_variants_only=False)

    async def update_product(
        self, session: AsyncSession, product_id: uuid.UUID, payload: ProductUpdate
    ) -> ProductDetailResponse:
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()

        data = payload.model_dump(exclude_unset=True)
        if "category_id" in data and data["category_id"] is not None:
            cat = await self.repository.get_category_by_id(session, data["category_id"])
            if cat is None:
                raise CategoryNotFoundError()
            product.category_id = data["category_id"]
        if "name" in data and data["name"] is not None:
            product.name = data["name"].strip()
        if "name_bn" in data and data["name_bn"] is not None:
            product.name_bn = data["name_bn"].strip()
        if "slug" in data and data["slug"] is not None:
            product.slug = await self._unique_product_slug(
                session,
                product.name,
                product.name_bn,
                explicit_slug=data["slug"],
                exclude_id=product_id,
            )
        if "short_description" in data:
            product.short_description = (
                data["short_description"].strip() if data["short_description"] else None
            )
        if "short_description_bn" in data:
            product.short_description_bn = (
                data["short_description_bn"].strip() if data["short_description_bn"] else None
            )
        if "description" in data:
            product.description = sanitize_rich_text(data["description"])
        if "description_bn" in data:
            product.description_bn = sanitize_rich_text(data["description_bn"])
        if "material" in data:
            product.material = data["material"].strip() if data["material"] else None
        if "material_bn" in data:
            product.material_bn = data["material_bn"].strip() if data["material_bn"] else None
        if "care_instructions" in data:
            product.care_instructions = sanitize_rich_text(data["care_instructions"])
        if "care_instructions_bn" in data:
            product.care_instructions_bn = sanitize_rich_text(data["care_instructions_bn"])
        if "base_price" in data and data["base_price"] is not None:
            product.base_price = data["base_price"]
        if "compare_at_price" in data:
            product.compare_at_price = data["compare_at_price"]
        if "cost_price" in data:
            product.cost_price = data["cost_price"]
        if "status" in data and data["status"] is not None:
            new_status = ProductStatus(data["status"])
            product.status = new_status.value
            if new_status == ProductStatus.ACTIVE and product.published_at is None:
                product.published_at = utc_now()
        if "is_featured" in data and data["is_featured"] is not None:
            product.is_featured = data["is_featured"]
        if "tags" in data and data["tags"] is not None:
            product.tags = list(data["tags"])
        if "weight_grams" in data:
            product.weight_grams = data["weight_grams"]

        product.updated_at = utc_now()
        session.add(product)
        await session.commit()
        return await self._hydrate_product_detail(session, product, active_variants_only=False)

    async def delete_product(self, session: AsyncSession, product_id: uuid.UUID) -> None:
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()
        now = utc_now()
        product.deleted_at = now
        product.status = ProductStatus.ARCHIVED.value
        product.updated_at = now
        session.add(product)
        await self.repository.replace_product_images(session, product.id, [])
        await session.commit()

    async def publish_product(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> ProductDetailResponse:
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()
        now = utc_now()
        product.status = ProductStatus.ACTIVE.value
        if product.published_at is None:
            product.published_at = now
        product.updated_at = now
        session.add(product)
        await session.commit()
        return await self._hydrate_product_detail(session, product, active_variants_only=False)

    async def unpublish_product(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> ProductDetailResponse:
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()
        product.status = ProductStatus.DRAFT.value
        product.updated_at = utc_now()
        session.add(product)
        await session.commit()
        return await self._hydrate_product_detail(session, product, active_variants_only=False)

    async def replace_product_options(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        options: Sequence[ProductOptionInput],
    ) -> ProductDetailResponse:
        """Replace product options and auto-generate Cartesian variants preserving matching SKUs."""
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()
        _validate_option_axes(options)

        # Snapshot existing option-name/value signatures mapped to their ProductVariant rows.
        old_options = await self.repository.get_options_for_product(session, product_id)
        old_opt_map = {o.id: o for o in old_options}
        old_vals = await self.repository.get_option_values_for_options(
            session, list(old_opt_map.keys())
        )
        old_val_map = {v.id: v for v in old_vals}
        old_variants = await self.repository.get_variants_for_products(
            session, [product_id], active_only=False
        )
        old_links = await self.repository.get_variant_option_links(
            session, [v.id for v in old_variants]
        )

        pairs_by_variant: dict[uuid.UUID, list[tuple[str, str]]] = defaultdict(list)
        for link in old_links:
            val_obj = old_val_map.get(link.option_value_id)
            if val_obj is None:
                continue
            opt_obj = old_opt_map.get(val_obj.option_id)
            if opt_obj is None:
                continue
            pairs_by_variant[link.variant_id].append((opt_obj.name, val_obj.value))

        existing_by_sig: dict[CombinationSignature, ProductVariant] = {}
        variants_by_id: dict[uuid.UUID, ProductVariant] = {v.id: v for v in old_variants}
        unlinked_variants: list[ProductVariant] = []
        for var in old_variants:
            pairs = pairs_by_variant.get(var.id, [])
            if pairs:
                existing_by_sig[make_combination_signature(pairs)] = var
            else:
                unlinked_variants.append(var)

        # Remove old option rows and links (variants themselves stay in place!).
        await self.repository.delete_options_for_product(session, product_id)
        if old_variants:
            await self.repository.delete_variant_links(session, [v.id for v in old_variants])

        if not options:
            await session.commit()
            return await self._hydrate_product_detail(session, product, active_variants_only=False)

        # Persist new options & values.
        new_value_lookup: dict[tuple[str, str], uuid.UUID] = {}
        for opt_idx, opt_in in enumerate(options):
            opt_row = ProductOption(
                product_id=product_id,
                name=opt_in.name.strip(),
                name_bn=opt_in.name_bn.strip(),
                position=opt_in.position if opt_in.position else opt_idx,
            )
            session.add(opt_row)
            await session.flush()
            for val_idx, val_in in enumerate(opt_in.values):
                val_row = ProductOptionValue(
                    option_id=opt_row.id,
                    value=val_in.value.strip(),
                    value_bn=val_in.value_bn.strip(),
                    color_hex=val_in.color_hex,
                    position=val_in.position if val_in.position else val_idx,
                )
                session.add(val_row)
                await session.flush()
                new_value_lookup[(opt_row.name.strip().lower(), val_row.value.strip().lower())] = (
                    val_row.id
                )

        # Gather existing SKUs globally by checking generated candidates via repo.
        reserved_skus = {v.sku.upper() for v in old_variants}
        plans, obsolete = compute_variant_combinations(
            product_slug=product.slug,
            options=options,
            existing_variants_by_signature=existing_by_sig,
            reserved_skus=reserved_skus,
        )

        # Carry forward initial stock/settings from Default variant for single-variant options.
        carry_src = (
            unlinked_variants[0]
            if len(plans) == 1 and unlinked_variants
            else None
        )

        now = utc_now()
        for plan in plans:
            if plan.preserved_variant_id is not None:
                var_row = variants_by_id[plan.preserved_variant_id]
                var_row.title = plan.title
                var_row.position = plan.position
                var_row.is_active = True
                var_row.updated_at = now
                session.add(var_row)
                await session.flush()
            else:
                unique_sku = await self._unique_sku(session, plan.sku)
                var_row = ProductVariant(
                    product_id=product_id,
                    sku=unique_sku,
                    title=plan.title,
                    price=None,
                    compare_at_price=None,
                    stock_quantity=carry_src.stock_quantity if carry_src else 0,
                    reserved_quantity=0,
                    low_stock_threshold=carry_src.low_stock_threshold if carry_src else 5,
                    allow_backorder=carry_src.allow_backorder if carry_src else False,
                    is_active=True,
                    position=plan.position,
                )
                session.add(var_row)
                await session.flush()

            for opt_name, opt_val in plan.option_pairs:
                val_id = new_value_lookup[(opt_name.strip().lower(), opt_val.strip().lower())]
                session.add(VariantOptionValue(variant_id=var_row.id, option_value_id=val_id))

        # Deactivate obsolete / previously unlinked default variants without breaking order history.
        for dead_var in [*obsolete, *unlinked_variants]:
            dead_var.is_active = False
            dead_var.updated_at = now
            session.add(dead_var)

        await session.commit()
        return await self._hydrate_product_detail(session, product, active_variants_only=False)

    async def update_variant(
        self, session: AsyncSession, variant_id: uuid.UUID, payload: ProductVariantUpdate
    ) -> ProductVariantResponse:
        variant = await self.repository.get_variant_by_id(session, variant_id)
        if variant is None:
            raise VariantNotFoundError()
        product = await self.repository.get_product_by_id(session, variant.product_id)
        if product is None:
            raise ProductNotFoundError()

        data = payload.model_dump(exclude_unset=True)
        if "sku" in data and data["sku"] is not None:
            cleaned_sku = data["sku"].strip().upper()
            if await self.repository.sku_exists(
                session, cleaned_sku, exclude_variant_id=variant_id
            ):
                raise DuplicateSkuError(details={"sku": cleaned_sku})
            variant.sku = cleaned_sku
        if "title" in data and data["title"] is not None:
            variant.title = data["title"].strip()
        if "price" in data:
            variant.price = data["price"]
        if "compare_at_price" in data:
            variant.compare_at_price = data["compare_at_price"]
        if "cost_price" in data:
            variant.cost_price = data["cost_price"]
        if "stock_quantity" in data and data["stock_quantity"] is not None:
            variant.stock_quantity = data["stock_quantity"]
        if "low_stock_threshold" in data and data["low_stock_threshold"] is not None:
            variant.low_stock_threshold = data["low_stock_threshold"]
        if "allow_backorder" in data and data["allow_backorder"] is not None:
            variant.allow_backorder = data["allow_backorder"]
        if "is_active" in data and data["is_active"] is not None:
            variant.is_active = data["is_active"]
        if "position" in data and data["position"] is not None:
            variant.position = data["position"]

        variant.updated_at = utc_now()
        session.add(variant)
        await session.commit()
        await session.refresh(variant)

        detail = await self._hydrate_product_detail(session, product, active_variants_only=False)
        for vr in detail.variants:
            if vr.id == variant_id:
                return vr
        raise VariantNotFoundError()

    async def replace_product_images(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        images: Sequence[ProductImageInput],
    ) -> list[ProductImageResponse]:
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()

        media_ids = list({img.media_id for img in images})
        media_rows = await self.media_service.get_by_ids(session, media_ids)
        missing = [str(mid) for mid in media_ids if mid not in media_rows]
        if missing:
            raise ReferencedMediaNotFoundError(details={"missing_media_ids": missing})

        prod_variants = await self.repository.get_variants_for_products(session, [product_id])
        valid_variant_ids = {v.id for v in prod_variants}
        for img in images:
            if img.variant_id is not None and img.variant_id not in valid_variant_ids:
                raise VariantNotFoundError(
                    "নির্বাচিত ভ্যারিয়েন্টটি এই পণ্যের অন্তর্ভুক্ত নয়।",
                    details={"variant_id": str(img.variant_id)},
                )

        new_rows = [
            ProductImage(
                product_id=product_id,
                variant_id=img.variant_id,
                media_id=img.media_id,
                alt_text=img.alt_text.strip()[:255] if img.alt_text else None,
                position=img.position if img.position else idx,
            )
            for idx, img in enumerate(images)
        ]
        saved = await self.repository.replace_product_images(session, product_id, new_rows)
        await session.commit()

        summaries = {mid: MediaSummary.from_model(row) for mid, row in media_rows.items()}
        return [
            ProductImageResponse(
                id=row.id,
                product_id=row.product_id,
                variant_id=row.variant_id,
                media_id=row.media_id,
                alt_text=row.alt_text,
                position=row.position,
                media=summaries.get(row.media_id),
            )
            for row in sorted(saved, key=lambda r: r.position)
        ]

    async def duplicate_product(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> ProductDetailResponse:
        source = await self.repository.get_product_by_id(session, product_id)
        if source is None:
            raise ProductNotFoundError()

        copy_name = f"{source.name[:193]} (Copy)"
        copy_name_bn = f"{source.name_bn[:194]} (কপি)"
        copy_slug = await self._unique_product_slug(session, f"{source.slug}-copy", copy_name_bn)

        cloned = Product(
            category_id=source.category_id,
            name=copy_name,
            name_bn=copy_name_bn,
            slug=copy_slug,
            short_description=source.short_description,
            short_description_bn=source.short_description_bn,
            description=source.description,
            description_bn=source.description_bn,
            material=source.material,
            material_bn=source.material_bn,
            care_instructions=source.care_instructions,
            care_instructions_bn=source.care_instructions_bn,
            base_price=source.base_price,
            compare_at_price=source.compare_at_price,
            status=ProductStatus.DRAFT.value,
            is_featured=False,
            tags=list(source.tags or []),
            weight_grams=source.weight_grams,
            published_at=None,
        )
        saved_clone = await self.repository.create_product(session, cloned)

        # Clone options & values
        old_options = await self.repository.get_options_for_product(session, product_id)
        old_vals = await self.repository.get_option_values_for_options(
            session, [o.id for o in old_options]
        )
        val_id_map: dict[uuid.UUID, uuid.UUID] = {}
        opt_id_map: dict[uuid.UUID, uuid.UUID] = {}
        for opt in old_options:
            new_opt = ProductOption(
                product_id=saved_clone.id,
                name=opt.name,
                name_bn=opt.name_bn,
                position=opt.position,
            )
            session.add(new_opt)
            await session.flush()
            opt_id_map[opt.id] = new_opt.id
        for val in old_vals:
            new_val = ProductOptionValue(
                option_id=opt_id_map[val.option_id],
                value=val.value,
                value_bn=val.value_bn,
                color_hex=val.color_hex,
                position=val.position,
            )
            session.add(new_val)
            await session.flush()
            val_id_map[val.id] = new_val.id

        # Clone active variants with fresh unique SKUs and 0 stock
        old_variants = await self.repository.get_variants_for_products(
            session, [product_id], active_only=True
        )
        old_links = await self.repository.get_variant_option_links(
            session, [v.id for v in old_variants]
        )
        variant_id_map: dict[uuid.UUID, uuid.UUID] = {}
        for var in old_variants:
            new_sku = await self._unique_sku(session, f"{var.sku}-COPY")
            new_var = ProductVariant(
                product_id=saved_clone.id,
                sku=new_sku,
                title=var.title,
                price=var.price,
                compare_at_price=var.compare_at_price,
                stock_quantity=0,
                reserved_quantity=0,
                low_stock_threshold=var.low_stock_threshold,
                allow_backorder=var.allow_backorder,
                is_active=True,
                position=var.position,
            )
            session.add(new_var)
            await session.flush()
            variant_id_map[var.id] = new_var.id
        for link in old_links:
            if link.variant_id in variant_id_map and link.option_value_id in val_id_map:
                session.add(
                    VariantOptionValue(
                        variant_id=variant_id_map[link.variant_id],
                        option_value_id=val_id_map[link.option_value_id],
                    )
                )

        # Clone image gallery links
        old_images = await self.repository.get_images_for_products(session, [product_id])
        for img in old_images:
            session.add(
                ProductImage(
                    product_id=saved_clone.id,
                    variant_id=variant_id_map.get(img.variant_id) if img.variant_id else None,
                    media_id=img.media_id,
                    alt_text=img.alt_text,
                    position=img.position,
                )
            )

        await session.commit()
        return await self._hydrate_product_detail(session, saved_clone, active_variants_only=False)

    async def bulk_action_products(
        self,
        session: AsyncSession,
        product_ids: Sequence[uuid.UUID],
        action: BulkProductAction,
    ) -> ProductBulkActionResponse:
        products = await self.repository.get_products_by_ids(session, product_ids)
        now = utc_now()
        for prod in products:
            if action == BulkProductAction.PUBLISH:
                prod.status = ProductStatus.ACTIVE.value
                if prod.published_at is None:
                    prod.published_at = now
            elif action == BulkProductAction.UNPUBLISH:
                prod.status = ProductStatus.DRAFT.value
            elif action == BulkProductAction.ARCHIVE:
                prod.status = ProductStatus.ARCHIVED.value
            elif action == BulkProductAction.FEATURE:
                prod.is_featured = True
            elif action == BulkProductAction.UNFEATURE:
                prod.is_featured = False
            elif action == BulkProductAction.DELETE:
                prod.deleted_at = now
                prod.status = ProductStatus.ARCHIVED.value
                await self.repository.replace_product_images(session, prod.id, [])
            prod.updated_at = now
            session.add(prod)
        await session.commit()
        return ProductBulkActionResponse(
            action=action,
            affected_count=len(products),
            message=f"{len(products)}টি পণ্যের ওপর কার্যক্রমটি সম্পন্ন হয়েছে।",
        )

    # ------------------------------------------------------------------
    # Cross-module service methods
    # ------------------------------------------------------------------

    async def get_variant_for_order(
        self,
        session: AsyncSession,
        variant_id: uuid.UUID,
        *,
        lock: bool = False,
    ) -> VariantOrderSnapshot | None:
        """Fetch product/variant snapshot with effective price and optional row lock."""
        variant = await self.repository.get_variant_by_id(session, variant_id, for_update=lock)
        if variant is None:
            return None
        product = await self.repository.get_product_by_id(
            session, variant.product_id, include_deleted=False
        )
        if product is None:
            return None

        images = await self.repository.get_images_for_products(session, [product.id])
        image_url: str | None = None
        preferred_img = next((i for i in images if i.variant_id == variant.id), None)
        if preferred_img is None and images:
            preferred_img = images[0]
        if preferred_img is not None:
            media = await self.media_service.get_by_id(session, preferred_img.media_id)
            if media is not None:
                image_url = build_variant_urls(media.public_id, secure_url=media.secure_url)[
                    "thumb"
                ]

        return VariantOrderSnapshot(
            product_id=product.id,
            product_name=product.name,
            product_name_bn=product.name_bn,
            slug=product.slug,
            variant_id=variant.id,
            variant_title=variant.title,
            sku=variant.sku,
            unit_price=effective_price(variant.price, product.base_price),
            unit_cost=variant.cost_price if variant.cost_price is not None else product.cost_price,
            compare_at_price=effective_compare_at_price(
                variant.compare_at_price, product.compare_at_price, variant.price
            ),
            weight_grams=product.weight_grams,
            image_url=image_url,
            stock_quantity=variant.stock_quantity,
            reserved_quantity=variant.reserved_quantity,
            available_stock=available_stock(variant.stock_quantity, variant.reserved_quantity),
            allow_backorder=variant.allow_backorder,
            is_active=variant.is_active,
            product_status=product.status,
        )

    async def update_product_rating_stats(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        rating_avg: float,
        rating_count: int,
    ) -> Product:
        """Update cached rating statistics on a product (called by `reviews` module)."""
        product = await self.repository.get_product_by_id(session, product_id)
        if product is None:
            raise ProductNotFoundError()
        clamped_count = max(0, int(rating_count))
        clamped_avg = round(max(0.0, min(5.0, float(rating_avg))), 2) if clamped_count > 0 else 0.0
        product.rating_avg = clamped_avg
        product.rating_count = clamped_count
        product.updated_at = utc_now()
        session.add(product)
        await session.flush()
        return product
