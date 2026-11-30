"""Local GPM endpoints: never accept arbitrary probe URLs or destinations."""
import asyncio
import logging
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import gpm

router = APIRouter(prefix='/api/gpm', tags=['GPM Portal'])
log = logging.getLogger(__name__)
portal: gpm.Portal | None = None
initialization_lock = threading.Lock()


def get_portal() -> gpm.Portal:
    global portal
    with initialization_lock:
        if portal is None:
            portal = gpm.create_portal()
        return portal


def shutdown():
    global portal
    with initialization_lock:
        previous, portal = portal, None
    if previous is not None:
        previous.pool.shutdown(wait=True, cancel_futures=True)


async def call(function, *args):
    try:
        return await asyncio.to_thread(function, *args)
    except gpm.GPMError as error:
        log.warning('Consulta GPM: %s', str(error))
        raise HTTPException(error.status, str(error)) from None


@router.get('/status')
def status():
    try:
        current = get_portal()
        return {'configured': bool(current.client._key.strip()), 'source_instance': current.client.instance,
                'last_success': current.plants['queried_at'] if current.plants else None,
                'network_fields_supported': False,
                'message': 'Este Swagger no documenta IP VPN, IP local ni puerto SSH.'}
    except gpm.GPMError as error:
        return {'configured': False, 'message': str(error), 'network_fields_supported': False}


def current() -> gpm.Portal:
    try:
        return get_portal()
    except gpm.GPMError as error:
        raise HTTPException(error.status, str(error)) from None


@router.get('/plants')
async def plants():
    return await call(current().list_plants)


@router.post('/plants/refresh')
async def refresh_plants():
    return await call(current().list_plants, True)


@router.post('/access')
async def access():
    result = await call(current().list_plants, True)
    return {'ok': True, 'count': len(result['items']), 'queried_at': result['queried_at']}


@router.get('/plants/{plant_id}/dataloggers')
async def dataloggers(plant_id: int):
    return await call(current().list_dataloggers, plant_id)


@router.post('/plants/{plant_id}/dataloggers/refresh')
async def refresh_dataloggers(plant_id: int):
    return await call(current().list_dataloggers, plant_id, True)


class StrictIn(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CheckIn(StrictIn):
    plant_id: int
    datalogger_ids: list[int] = Field(min_length=1, max_length=100)


@router.post('/check')
async def check(payload: CheckIn):
    try:
        return await current().check(payload.plant_id, payload.datalogger_ids)
    except gpm.GPMError as error:
        raise HTTPException(error.status, str(error)) from None


class ConnectionIn(StrictIn):
    host: str = Field(min_length=1, max_length=64)
    port: int = Field(ge=1, le=65535)
    confirmed: Literal[True]


class SelectionIn(StrictIn):
    datalogger_id: int
    connection: ConnectionIn | None = None
    local_equipment_id: str | None = Field(default=None, max_length=64)


class PreviewIn(StrictIn):
    plant_id: int
    selections: list[SelectionIn] = Field(min_length=1, max_length=100)
    mode: Literal['configure', 'import', 'link']
    local_plant_id: str | None = Field(default=None, max_length=64)
    new_plant_name: str | None = Field(default=None, min_length=1, max_length=100)


@router.post('/preview')
async def preview(payload: PreviewIn):
    return await call(current().preview, payload.plant_id,
                      [item.model_dump() for item in payload.selections], payload.mode,
                      payload.local_plant_id, payload.new_plant_name)


class CommitIn(StrictIn):
    review_token: str = Field(min_length=1, max_length=128)
    confirmed: Literal[True]


@router.post('/commit')
async def commit(payload: CommitIn):
    return await call(current().commit, payload.review_token)
