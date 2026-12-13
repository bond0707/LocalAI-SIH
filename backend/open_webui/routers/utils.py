from __future__ import annotations


from anyio import CapacityLimiter, to_thread
from open_webui.utils.local_exports import MEDIA, ExportForm, render_export

import black
from fastapi import APIRouter, Depends, HTTPException, Response
from open_webui.models.chats import ChatTitleMessagesForm
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.misc import get_gravatar_url
from open_webui.utils.pdf_generator import PDFGenerator
from pydantic import BaseModel, Field

router = APIRouter()


_export_slots = CapacityLimiter(2)


@router.post('/export')
async def export_response(form_data: ExportForm, user=Depends(get_verified_user)):
    try:
        payload = await to_thread.run_sync(render_export, form_data, limiter=_export_slots)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        payload,
        media_type=MEDIA[form_data.format],
        headers={'Content-Disposition': f'attachment; filename="response.{form_data.format}"'},
    )


@router.get('/gravatar')
async def get_gravatar(email: str, user=Depends(get_verified_user)):
    return get_gravatar_url(email)


class CodeForm(BaseModel):
    code: str = Field(max_length=100_000)


@router.post('/code/format')
async def format_code(form_data: CodeForm, user=Depends(get_admin_user)):
    try:
        formatted_code = black.format_str(form_data.code, mode=black.Mode())
        return {'code': formatted_code}
    except black.NothingChanged:
        return {'code': form_data.code}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post('/pdf')
async def download_chat_as_pdf(form_data: ChatTitleMessagesForm, user=Depends(get_verified_user)):
    try:
        if len(form_data.messages) > 500 or sum(len(str(m.get('content', ''))) for m in form_data.messages) > 500_000:
            raise HTTPException(413, 'Split the conversation before exporting a PDF.')
        pdf_bytes = await to_thread.run_sync(PDFGenerator(form_data).generate_chat_pdf, limiter=_export_slots)

        return Response(
            content=pdf_bytes,
            media_type='application/pdf',
            headers={'Content-Disposition': 'attachment;filename=chat.pdf'},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, 'Unable to export this conversation as PDF.') from exc
