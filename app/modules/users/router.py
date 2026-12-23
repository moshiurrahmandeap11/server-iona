"""Customer self-service HTTP routes (`/me` and `/me/addresses`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.core.security import clear_auth_cookies
from app.modules.users import service as user_service
from app.modules.users.schemas import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    ChangePasswordRequest,
    UserProfileResponse,
    UserUpdateRequest,
)
from app.shared.schemas import MessageResponse

router = APIRouter(prefix="/me", tags=["users"])


@router.get(
    "",
    response_model=UserProfileResponse,
    operation_id="get_my_profile",
    summary="Get authenticated user's profile, roles, and permissions",
)
async def get_my_profile(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserProfileResponse:
    return await user_service.get_my_profile(session, current_user)


@router.patch(
    "",
    response_model=UserProfileResponse,
    operation_id="update_my_profile",
    summary="Update authenticated user's profile",
)
async def update_my_profile(
    payload: UserUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserProfileResponse:
    return await user_service.update_my_profile(session, current_user, payload)


@router.delete(
    "",
    response_model=MessageResponse,
    operation_id="delete_my_account",
    summary="Soft-delete authenticated user's account",
)
async def delete_my_account(
    response: Response,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await user_service.soft_delete_me(session, current_user)
    clear_auth_cookies(response)
    return MessageResponse(message="আপনার অ্যাকাউন্টটি সফলভাবে মুছে ফেলা হয়েছে।")


@router.post(
    "/change-password",
    response_model=MessageResponse,
    operation_id="change_my_password",
    summary="Change authenticated user's password",
)
async def change_my_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await user_service.change_my_password(session, current_user, payload)
    return MessageResponse(message="পাসওয়ার্ড সফলভাবে পরিবর্তন করা হয়েছে।")


@router.get(
    "/addresses",
    response_model=list[AddressResponse],
    operation_id="list_my_addresses",
    summary="List saved shipping addresses",
)
async def list_my_addresses(
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[AddressResponse]:
    return await user_service.list_my_addresses(session, current_user.id)


@router.post(
    "/addresses",
    response_model=AddressResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="create_my_address",
    summary="Create a new shipping address",
)
async def create_my_address(
    payload: AddressCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AddressResponse:
    return await user_service.create_my_address(session, current_user.id, payload)


@router.get(
    "/addresses/{address_id}",
    response_model=AddressResponse,
    operation_id="get_my_address",
    summary="Get a single saved shipping address",
)
async def get_my_address(
    address_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AddressResponse:
    return await user_service.get_my_address(session, current_user.id, address_id)


@router.patch(
    "/addresses/{address_id}",
    response_model=AddressResponse,
    operation_id="update_my_address",
    summary="Update a saved shipping address",
)
async def update_my_address(
    address_id: UUID,
    payload: AddressUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AddressResponse:
    return await user_service.update_my_address(session, current_user.id, address_id, payload)


@router.delete(
    "/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="delete_my_address",
    summary="Delete a saved shipping address",
)
async def delete_my_address(
    address_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await user_service.delete_my_address(session, current_user.id, address_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/addresses/{address_id}/default",
    response_model=AddressResponse,
    operation_id="set_default_address",
    summary="Set a saved address as the default shipping address",
)
async def set_default_address(
    address_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AddressResponse:
    return await user_service.set_default_address(session, current_user.id, address_id)
