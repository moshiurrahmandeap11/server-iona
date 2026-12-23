"""Tests for media (Cloudinary + Pillow) and bilingual catalog modules."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.database import get_session
from app.core.exceptions import register_exception_handlers
from app.core.permissions import CurrentUser, get_current_user
from app.modules.catalog.admin_router import (
    admin_router as catalog_admin_router,
)
from app.modules.catalog.admin_router import (
    get_catalog_service as get_admin_catalog_service,
)
from app.modules.catalog.exceptions import InvalidOptionConfigError
from app.modules.catalog.models import Category, Product, ProductImage, ProductVariant
from app.modules.catalog.router import (
    get_catalog_service as get_public_catalog_service,
)
from app.modules.catalog.router import (
    router as catalog_public_router,
)
from app.modules.catalog.schemas import (
    CategorySummary,
    CategoryTreeNode,
    ProductDetailResponse,
    ProductFiltersResponse,
    ProductOptionInput,
    ProductOptionValueInput,
)
from app.modules.catalog.service import (
    CatalogService,
    _validate_option_axes,
    available_stock,
    build_category_tree,
    collect_descendant_category_ids,
    compute_variant_combinations,
    effective_compare_at_price,
    effective_price,
    generate_bilingual_slug,
    make_combination_signature,
    sanitize_rich_text,
)
from app.modules.media.admin_router import (
    admin_router as media_admin_router,
)
from app.modules.media.admin_router import (
    get_media_service,
)
from app.modules.media.cloudinary_client import (
    CloudinaryClient,
    CloudinaryUploadResult,
    build_variant_urls,
)
from app.modules.media.exceptions import (
    CloudinaryNotConfiguredError,
    ImageTooLargeError,
    InvalidImageError,
    InvalidMediaFolderError,
    MediaInUseError,
    MediaNotFoundError,
)
from app.modules.media.models import MediaFile, MediaFolder
from app.modules.media.service import (
    MAX_IMAGE_SIZE_BYTES,
    MediaService,
    normalize_folder,
    validate_image_bytes,
)
from app.shared.enums import ProductStatus
from app.shared.ids import uuid7


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (40, 30)) -> bytes:
    mode = "RGB" if fmt.upper() == "JPEG" else "RGBA"
    img = Image.new(mode, size, color=(120, 40, 80))
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_current_user(*, permissions: frozenset[str], is_super_admin: bool = False) -> CurrentUser:
    return CurrentUser(
        id=uuid7(),
        email="staff@iona.bd",
        full_name="Staff User",
        phone="01711111111",
        roles=frozenset({"staff"}),
        permissions=permissions,
        is_staff=True,
        is_super_admin=is_super_admin,
        perm_ver=1,
    )


def _make_media_row(**overrides: object) -> MediaFile:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "id": uuid7(),
        "provider": "cloudinary",
        "public_id": "iona/products/sample_borka",
        "url": "http://res.cloudinary.com/demo-cloud/image/upload/v1/iona/products/sample_borka.png",
        "secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/iona/products/sample_borka.png",
        "format": "png",
        "mime_type": "image/png",
        "size_bytes": 1024,
        "width": 800,
        "height": 1000,
        "alt_text": "Dubai Cherry Borka",
        "folder": MediaFolder.PRODUCTS.value,
        "uploaded_by": None,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return MediaFile(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Media validation & Cloudinary tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pil_fmt", "expected_ext", "expected_mime"),
    [
        ("JPEG", "jpg", "image/jpeg"),
        ("PNG", "png", "image/png"),
        ("WEBP", "webp", "image/webp"),
    ],
)
def test_validate_image_bytes_accepts_allowed_formats(
    pil_fmt: str, expected_ext: str, expected_mime: str
) -> None:
    payload = _make_image_bytes(pil_fmt, (64, 48))
    result = validate_image_bytes(payload)
    assert result.format == expected_ext
    assert result.mime_type == expected_mime
    assert result.width == 64
    assert result.height == 48
    assert result.size_bytes == len(payload)


def test_validate_image_bytes_rejects_empty_spoofed_corrupt_and_unsupported() -> None:
    with pytest.raises(InvalidImageError):
        validate_image_bytes(b"")

    # Spoofed HTML/script disguised as image bytes
    with pytest.raises(InvalidImageError):
        validate_image_bytes(b"\x89PNG\r\n\x1a\n<script>alert(1)</script>")

    # Plain text pretending to be jpg
    with pytest.raises(InvalidImageError):
        validate_image_bytes(b"not really an image file at all")

    # Truncated real PNG
    valid_png = _make_image_bytes("PNG", (50, 50))
    with pytest.raises(InvalidImageError):
        validate_image_bytes(valid_png[: len(valid_png) // 2])

    # Unsupported format (GIF)
    gif_bytes = _make_image_bytes("GIF", (20, 20))
    with pytest.raises(InvalidImageError):
        validate_image_bytes(gif_bytes)

    # Oversized payload (> 5 MB)
    with pytest.raises(ImageTooLargeError):
        validate_image_bytes(b"x" * (MAX_IMAGE_SIZE_BYTES + 1))


def test_normalize_folder_validation() -> None:
    assert normalize_folder(MediaFolder.PRODUCTS) == "iona/products"
    assert normalize_folder("/iona/categories/") == "iona/categories"
    with pytest.raises(InvalidMediaFolderError):
        normalize_folder("iona/secrets")


def test_build_variant_urls_responsive_transformations() -> None:
    secure = "https://res.cloudinary.com/demo-cloud/image/upload/v123/iona/products/abc.jpg"
    variants = build_variant_urls("iona/products/abc", secure_url=secure)
    assert "c_limit,w_300,f_auto,q_auto" in variants["thumb"]
    assert "c_limit,w_800,f_auto,q_auto" in variants["medium"]
    assert "c_limit,w_1600,f_auto,q_auto" in variants["large"]
    assert variants["thumb"].endswith("/v123/iona/products/abc.jpg")

    from_cloud = build_variant_urls("iona/products/xyz", cloud_name="demo-cloud")
    assert from_cloud["thumb"].startswith(
        "https://res.cloudinary.com/demo-cloud/image/upload/c_limit,w_300,f_auto,q_auto/"
    )


async def test_cloudinary_client_upload_and_destroy_mocked() -> None:
    client = CloudinaryClient(cloud_name="demo-cloud", api_key="key", api_secret="secret")
    with (
        patch("app.modules.media.cloudinary_client.cloudinary.config") as mock_cfg,
        patch(
            "app.modules.media.cloudinary_client.cloudinary.uploader.upload",
            return_value={
                "public_id": "iona/products/test123",
                "url": "http://res.cloudinary.com/demo-cloud/image/upload/v1/iona/products/test123.png",
                "secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/iona/products/test123.png",
                "format": "png",
                "bytes": 420,
                "width": 40,
                "height": 30,
            },
        ) as mock_upload,
        patch(
            "app.modules.media.cloudinary_client.cloudinary.uploader.destroy",
            return_value={"result": "ok"},
        ) as mock_destroy,
    ):
        res = await client.upload_image(_make_image_bytes("PNG"), folder="iona/products")
        assert res.public_id == "iona/products/test123"
        assert res.secure_url.startswith("https://")
        assert mock_cfg.called
        assert mock_upload.called

        deleted = await client.destroy_image("iona/products/test123")
        assert deleted is True
        assert mock_destroy.called


async def test_cloudinary_client_requires_credentials() -> None:
    client = CloudinaryClient(cloud_name="", api_key="", api_secret="")
    with pytest.raises(CloudinaryNotConfiguredError):
        await client.upload_image(_make_image_bytes("PNG"), folder="iona/products")


async def test_media_service_upload_and_reference_guarded_delete() -> None:
    media_row = _make_media_row()
    repo = MagicMock()
    repo.create = AsyncMock(return_value=media_row)
    repo.get_by_id = AsyncMock(return_value=media_row)
    repo.delete = AsyncMock(return_value=None)

    cloud = MagicMock()
    cloud.upload_image = AsyncMock(
        return_value=CloudinaryUploadResult(
            public_id=media_row.public_id,
            url=media_row.url,
            secure_url=media_row.secure_url,
            format="png",
            bytes=1024,
            width=40,
            height=30,
        )
    )
    cloud.destroy_image = AsyncMock(return_value=True)

    session = MagicMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    # Upload succeeds
    service = MediaService(repository=repo, cloudinary_client=cloud, reference_checkers=[])
    uploaded = await service.upload_image(
        session, data=_make_image_bytes("PNG"), folder=MediaFolder.PRODUCTS, alt_text=" Borka "
    )
    assert uploaded.public_id == media_row.public_id
    assert "c_limit,w_300" in uploaded.variants.thumb
    cloud.upload_image.assert_awaited_once()
    session.commit.assert_awaited_once()

    # Delete refused when checker reports in-use
    in_use_checker = AsyncMock(return_value="product_image")
    guarded_service = MediaService(
        repository=repo, cloudinary_client=cloud, reference_checkers=[in_use_checker]
    )
    with pytest.raises(MediaInUseError):
        await guarded_service.delete_media(session, media_row.id)
    cloud.destroy_image.assert_not_awaited()

    # Delete succeeds when unreferenced
    free_checker = AsyncMock(return_value=None)
    free_service = MediaService(
        repository=repo, cloudinary_client=cloud, reference_checkers=[free_checker]
    )
    await free_service.delete_media(session, media_row.id)
    cloud.destroy_image.assert_awaited_once_with(media_row.public_id)
    repo.delete.assert_awaited_once_with(session, media_row)

    # Delete raises MediaNotFoundError for missing row
    repo.get_by_id = AsyncMock(return_value=None)
    with pytest.raises(MediaNotFoundError):
        await free_service.delete_media(session, uuid7())


async def test_media_service_cleans_up_cloudinary_on_db_failure() -> None:
    repo = MagicMock()
    repo.create = AsyncMock(side_effect=RuntimeError("db down"))
    cloud = MagicMock()
    cloud.upload_image = AsyncMock(
        return_value=CloudinaryUploadResult(
            public_id="iona/products/orphan",
            url="http://example.com/o.png",
            secure_url="https://example.com/o.png",
            format="png",
            bytes=100,
            width=10,
            height=10,
        )
    )
    cloud.destroy_image = AsyncMock(return_value=True)
    session = MagicMock()
    session.rollback = AsyncMock()

    service = MediaService(repository=repo, cloudinary_client=cloud, reference_checkers=[])
    with pytest.raises(RuntimeError, match="db down"):
        await service.upload_image(
            session, data=_make_image_bytes("PNG"), folder=MediaFolder.PRODUCTS
        )
    session.rollback.assert_awaited_once()
    cloud.destroy_image.assert_awaited_once_with("iona/products/orphan")


# ---------------------------------------------------------------------------
# Catalog pure logic tests
# ---------------------------------------------------------------------------


def test_generate_bilingual_slug() -> None:
    assert generate_bilingual_slug("Dubai Cherry Borka", "দুবাই চেরি বোরকা") == "dubai-cherry-borka"
    # Fallback to Bangla when English is empty/symbols
    bn_slug = generate_bilingual_slug("!!!", "কাঁচের চুড়ি সেট")
    assert "কাঁচের" in bn_slug
    assert "চুড়ি" in bn_slug
    # Explicit slug respected
    assert generate_bilingual_slug("Ignored Name", "নাম", explicit_slug="Eid Special 2026") == (
        "eid-special-2026"
    )
    assert generate_bilingual_slug("", "", explicit_slug="ঈদ কালেকশন") == "ঈদ-কালেকশন"


def test_category_tree_builder_and_descendants() -> None:
    now = datetime.now(UTC)
    root_a = Category(
        id=uuid7(),
        name="Borka",
        name_bn="বোরকা",
        slug="borka",
        sort_order=1,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    child_a1 = Category(
        id=uuid7(),
        parent_id=root_a.id,
        name="Dubai Borka",
        name_bn="দুবাই বোরকা",
        slug="dubai-borka",
        sort_order=2,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    child_a2 = Category(
        id=uuid7(),
        parent_id=root_a.id,
        name="Abaya",
        name_bn="আবায়া",
        slug="abaya",
        sort_order=1,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    hidden_child = Category(
        id=uuid7(),
        parent_id=root_a.id,
        name="Hidden",
        name_bn="লুকানো",
        slug="hidden",
        sort_order=3,
        is_active=False,
        created_at=now,
        updated_at=now,
    )
    grandchild = Category(
        id=uuid7(),
        parent_id=child_a2.id,
        name="Embroidered Abaya",
        name_bn="এমব্রয়ডারি আবায়া",
        slug="embroidered-abaya",
        sort_order=1,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    # Introduce cycle between two separate nodes to verify cycle-safety
    cyc_id_1 = uuid7()
    cyc_id_2 = uuid7()
    cyc_1 = Category(
        id=cyc_id_1,
        parent_id=cyc_id_2,
        name="Cyc1",
        name_bn="সাইক১",
        slug="cyc1",
        sort_order=9,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    cyc_2 = Category(
        id=cyc_id_2,
        parent_id=cyc_id_1,
        name="Cyc2",
        name_bn="সাইক২",
        slug="cyc2",
        sort_order=10,
        is_active=True,
        created_at=now,
        updated_at=now,
    )

    all_cats = [root_a, child_a1, child_a2, hidden_child, grandchild, cyc_1, cyc_2]
    tree = build_category_tree(all_cats, include_inactive=False)
    borka_node = next(n for n in tree if n.slug == "borka")
    # Sorted by sort_order: Abaya (1), Dubai Borka (2); Hidden excluded
    assert [c.slug for c in borka_node.children] == ["abaya", "dubai-borka"]
    assert [g.slug for g in borka_node.children[0].children] == ["embroidered-abaya"]

    # Descendant collection includes root + active descendants only
    desc = collect_descendant_category_ids(all_cats, root_a.id, active_only=True)
    assert set(desc) == {root_a.id, child_a1.id, child_a2.id, grandchild.id}
    assert hidden_child.id not in desc

    # Cycle does not hang BFS
    cyc_desc = collect_descendant_category_ids(all_cats, cyc_id_1, active_only=True)
    assert set(cyc_desc) == {cyc_id_1, cyc_id_2}


def test_option_variant_cartesian_generation_preserves_existing_sku_and_stock() -> None:
    prod_id = uuid7()
    existing_keep = ProductVariant(
        id=uuid7(),
        product_id=prod_id,
        sku="CUSTOM-BLK-52",
        title="Black / 52",
        price=195000,
        stock_quantity=14,
        reserved_quantity=2,
        is_active=True,
    )
    existing_obsolete = ProductVariant(
        id=uuid7(),
        product_id=prod_id,
        sku="CUSTOM-RED-50",
        title="Red / 50",
        price=190000,
        stock_quantity=3,
        reserved_quantity=0,
        is_active=True,
    )

    existing_by_sig = {
        make_combination_signature([("Size", "52"), ("Color", "Black")]): existing_keep,
        make_combination_signature([("Color", "Red"), ("Size", "50")]): existing_obsolete,
    }

    options = [
        ProductOptionInput(
            name="Color",
            name_bn="রঙ",
            values=[
                ProductOptionValueInput(value="Black", value_bn="কালো", color_hex="#000000"),
                ProductOptionValueInput(value="Maroon", value_bn="মেরুন", color_hex="#800000"),
            ],
        ),
        ProductOptionInput(
            name="Size",
            name_bn="সাইজ",
            values=[
                ProductOptionValueInput(value="52", value_bn="৫২"),
                ProductOptionValueInput(value="54", value_bn="৫৪"),
            ],
        ),
    ]

    _validate_option_axes(options)
    plans, obsolete = compute_variant_combinations(
        product_slug="dubai-borka",
        options=options,
        existing_variants_by_signature=existing_by_sig,
        reserved_skus={"CUSTOM-BLK-52", "CUSTOM-RED-50"},
    )
    assert len(plans) == 4
    preserved = next(p for p in plans if p.title == "Black / 52")
    assert preserved.preserved_variant_id == existing_keep.id
    assert preserved.sku == "CUSTOM-BLK-52"

    # Other 3 combinations get fresh unique SKUs
    fresh = [p for p in plans if p.preserved_variant_id is None]
    assert len(fresh) == 3
    assert len({p.sku for p in fresh}) == 3
    assert all(p.sku.startswith("IONA-") for p in fresh)

    # Red / 50 flagged obsolete
    assert [v.id for v in obsolete] == [existing_obsolete.id]


def test_validate_option_axes_rejects_duplicates() -> None:
    dup_opt = [
        ProductOptionInput(
            name="Size",
            name_bn="সাইজ",
            values=[ProductOptionValueInput(value="M", value_bn="এম")],
        ),
        ProductOptionInput(
            name="size",
            name_bn="সাইজ",
            values=[ProductOptionValueInput(value="L", value_bn="এল")],
        ),
    ]
    with pytest.raises(InvalidOptionConfigError):
        _validate_option_axes(dup_opt)

    dup_val = [
        ProductOptionInput(
            name="Color",
            name_bn="রঙ",
            values=[
                ProductOptionValueInput(value="Black", value_bn="কালো"),
                ProductOptionValueInput(value="black", value_bn="কালো"),
            ],
        )
    ]
    with pytest.raises(InvalidOptionConfigError):
        _validate_option_axes(dup_val)


def test_effective_price_and_available_stock_helpers() -> None:
    assert effective_price(None, 185000) == 185000
    assert effective_price(210000, 185000) == 210000
    assert effective_compare_at_price(None, 220000, None) == 220000
    assert effective_compare_at_price(None, 220000, 210000) is None
    assert effective_compare_at_price(240000, 220000, 210000) == 240000
    assert available_stock(10, 3) == 7
    assert available_stock(2, 5) == 0


def test_sanitize_rich_text_strips_xss_and_keeps_safe_markup() -> None:
    dirty = (
        '<h2>দুবাই চেরি বোরকা</h2>'
        '<p onclick="alert(1)" style="color:red">উন্নত <strong>ফেব্রিক</strong></p>'
        '<script>alert("xss")</script>'
        '<iframe src="https://evil.example"></iframe>'
        '<a href="javascript:alert(1)" onmouseover="evil()">Bad Link</a> '
        '<a href="https://iona.bd/size-guide" target="_blank">Size Guide</a>'
    )
    cleaned = sanitize_rich_text(dirty)
    assert cleaned is not None
    assert "<script" not in cleaned.lower()
    assert "alert(" not in cleaned
    assert "<iframe" not in cleaned.lower()
    assert "onclick" not in cleaned.lower()
    assert "onmouseover" not in cleaned.lower()
    assert "style=" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()
    assert "<h2>দুবাই চেরি বোরকা</h2>" in cleaned
    assert "<strong>ফেব্রিক</strong>" in cleaned
    assert 'href="https://iona.bd/size-guide"' in cleaned
    assert 'rel="noopener noreferrer"' in cleaned
    assert sanitize_rich_text("   ") is None
    assert sanitize_rich_text(None) is None


async def test_catalog_service_rating_stats_and_variant_snapshot() -> None:
    prod = Product(
        id=uuid7(),
        category_id=uuid7(),
        name="Glass Bangles",
        name_bn="কাঁচের চুড়ি",
        slug="glass-bangles",
        base_price=45000,
        compare_at_price=55000,
        status=ProductStatus.ACTIVE.value,
        weight_grams=180,
    )
    var = ProductVariant(
        id=uuid7(),
        product_id=prod.id,
        sku="IONA-BNGL-01",
        title="Red / 2.6",
        price=None,
        stock_quantity=20,
        reserved_quantity=4,
        is_active=True,
    )
    media = _make_media_row(id=uuid7())
    img = ProductImage(product_id=prod.id, variant_id=var.id, media_id=media.id, position=0)

    repo = MagicMock()
    repo.get_product_by_id = AsyncMock(return_value=prod)
    repo.get_variant_by_id = AsyncMock(return_value=var)
    repo.get_images_for_products = AsyncMock(return_value=[img])

    media_svc = MagicMock()
    media_svc.get_by_id = AsyncMock(return_value=media)

    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    service = CatalogService(repository=repo, media_service=media_svc)
    updated = await service.update_product_rating_stats(session, prod.id, 4.786, 12)
    assert updated.rating_avg == 4.79
    assert updated.rating_count == 12

    snap = await service.get_variant_for_order(session, var.id, lock=True)
    assert snap is not None
    assert snap.unit_price == 45000  # fell back to base_price
    assert snap.compare_at_price == 55000
    assert snap.available_stock == 16
    assert snap.image_url is not None and "c_limit,w_300" in snap.image_url
    repo.get_variant_by_id.assert_awaited_once_with(session, var.id, for_update=True)


# ---------------------------------------------------------------------------
# Route ordering & RBAC permission tests
# ---------------------------------------------------------------------------


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(media_admin_router, prefix="/api/v1")
    app.include_router(catalog_public_router, prefix="/api/v1")
    app.include_router(catalog_admin_router, prefix="/api/v1")

    async def _fake_session() -> object:
        yield MagicMock()

    app.dependency_overrides[get_session] = _fake_session
    return app


def test_static_routes_precede_dynamic_param_routes() -> None:
    pub_paths = [getattr(r, "path", "") for r in catalog_public_router.routes]
    assert pub_paths.index("/products/filters") < pub_paths.index("/products/{slug}")

    adm_paths = [getattr(r, "path", "") for r in catalog_admin_router.routes]
    assert adm_paths.index("/admin/categories/reorder") < adm_paths.index(
        "/admin/categories/{category_id}"
    )
    assert adm_paths.index("/admin/products/bulk") < adm_paths.index(
        "/admin/products/{product_id}"
    )


async def test_route_permissions_enforced() -> None:
    app = _build_test_app()

    fake_cat_svc = MagicMock()
    fake_cat_svc.get_category_tree = AsyncMock(return_value=[])
    fake_cat_svc.get_public_filters = AsyncMock(
        return_value=ProductFiltersResponse(min_price=0, max_price=0, options=[], categories=[])
    )
    fake_cat_svc.create_category = AsyncMock()
    fake_cat_svc.delete_category = AsyncMock(return_value=None)
    fake_cat_svc.publish_product = AsyncMock(
        return_value=ProductDetailResponse(
            id=uuid7(),
            category_id=uuid7(),
            name="Borka",
            name_bn="বোরকা",
            slug="borka",
            base_price=150000,
            rating_avg=0.0,
            rating_count=0,
            status=ProductStatus.ACTIVE.value,
            is_featured=False,
            in_stock=False,
            total_available_stock=0,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    fake_media_svc = MagicMock()
    fake_media_svc.delete_media = AsyncMock(return_value=None)

    app.dependency_overrides[get_public_catalog_service] = lambda: fake_cat_svc
    app.dependency_overrides[get_admin_catalog_service] = lambda: fake_cat_svc
    app.dependency_overrides[get_media_service] = lambda: fake_media_svc

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Unauthenticated admin calls fail with 401
        r = await client.delete(f"/api/v1/admin/media/{uuid.uuid4()}")
        assert r.status_code == 401

        # Public routes work without auth
        assert (await client.get("/api/v1/categories")).status_code == 200
        assert (await client.get("/api/v1/products/filters")).status_code == 200

        # Staff lacking media:delete gets 403
        app.dependency_overrides[get_current_user] = lambda: _make_current_user(
            permissions=frozenset({"media:upload", "product:read"})
        )
        r = await client.delete(f"/api/v1/admin/media/{uuid.uuid4()}")
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "PERMISSION_DENIED"

        # Publishing without product:publish gets 403
        r = await client.post(f"/api/v1/admin/products/{uuid.uuid4()}/publish")
        assert r.status_code == 403

        # Creating an active product directly without product:publish gets 403
        app.dependency_overrides[get_current_user] = lambda: _make_current_user(
            permissions=frozenset({"product:create"})
        )
        r = await client.post(
            "/api/v1/admin/products",
            json={
                "category_id": str(uuid.uuid4()),
                "name": "Test Borka",
                "name_bn": "টেস্ট বোরকা",
                "base_price": 150000,
                "status": "active",
            },
        )
        assert r.status_code == 403

        # Staff WITH product:publish and media:delete succeeds
        app.dependency_overrides[get_current_user] = lambda: _make_current_user(
            permissions=frozenset({"product:publish", "media:delete"})
        )
        r = await client.post(f"/api/v1/admin/products/{uuid.uuid4()}/publish")
        assert r.status_code == 200
        assert r.json()["status"] == "active"

        r = await client.delete(f"/api/v1/admin/media/{uuid.uuid4()}")
        assert r.status_code == 200

        # Bulk delete requires product:delete even if caller has product:update
        app.dependency_overrides[get_current_user] = lambda: _make_current_user(
            permissions=frozenset({"product:update"})
        )
        r = await client.post(
            "/api/v1/admin/products/bulk",
            json={"product_ids": [str(uuid.uuid4())], "action": "delete"},
        )
        assert r.status_code == 403

    # Also ensure unused imports aren't flagged (sanity assertion on CategorySummary/TreeNode)
    assert CategoryTreeNode.model_fields["children"] is not None
    assert CategorySummary.model_fields["name_bn"] is not None
