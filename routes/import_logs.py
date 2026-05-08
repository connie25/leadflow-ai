# routes/import_logs.py
# 导入历史记录：列表、行详情、Excel 报告导出

import traceback
import openpyxl
from io import BytesIO
from flask import Blueprint, request, jsonify, send_file
from models import db, Lead, ImportBatch
from models import ImportLogDetail

import_logs_bp = Blueprint("import_logs", __name__)

# 来源类型关键词映射
_SOURCE_MAP = {
    'excel': 'excel',
    'social': 'social',
    'customs': 'customs'
}

def _detect_source_type(raw_source: str) -> str:
    raw = (raw_source or '').lower()
    for keyword, key in _SOURCE_MAP.items():
        if keyword in raw:
            return key
    return 'excel' 
    

@import_logs_bp.route('/api/cleaner/import-logs', methods=['GET'])
def get_import_logs():
    """获取导入历史列表（清洗历史页面）"""
    try:
        source_type = request.args.get('source_type', '') or request.args.get('source', '')
        page = request.args.get('page', 1, type=int)
        page_size = request.args.get('page_size', 20, type=int)
        operator_id = request.args.get('operator_id', '')

        query = ImportBatch.query.order_by(ImportBatch.created_at.desc())

        if operator_id:
            try:
                query = query.filter(ImportBatch.operator_id == int(operator_id))
            except ValueError:
                pass

        if source_type and source_type != 'all':
            source_map = {'excel': 'excel', 'csv': 'csv', 'instagram': 'instagram', 'customs': 'customs'}
            if source_type in source_map:
                query = query.filter(ImportBatch.source_type.like(f'%{source_map[source_type]}%'))

        all_logs = query.all()

        stats_total_customers = sum(log.success_count or 0 for log in all_logs)
        stats_total_rows = sum(log.total_count or 0 for log in all_logs)
        stats_success_rate = round(stats_total_customers / stats_total_rows * 100) if stats_total_rows else 0

        paged_logs = all_logs[(page - 1) * page_size: page * page_size]

        result_logs = []
        for log in paged_logs:
            success = log.success_count or 0
            skip = log.skip_count or 0
            new_count = getattr(log, 'new_count', success) or success
            update_count = getattr(log, 'update_count', 0) or 0
            duplicate_count = getattr(log, 'duplicate_count', 0) or 0
            error_count = getattr(log, 'error_count', 0) or 0
            import_mode = getattr(log, 'import_mode', 'standard') or 'standard'

            if duplicate_count == 0 and error_count == 0 and skip > 0:
                duplicate_count = skip

            result_logs.append({
                'id': log.id,
                'batch_code': log.batch_code,
                'filename': log.file_name or '',
                'source_type': _detect_source_type(log.source_type),
                'import_mode': import_mode,
                'total_count': log.total_count or 0,
                'success_count': new_count + update_count,
                'new_count': new_count,
                'update_count': update_count,
                'duplicate_count': duplicate_count,
                'error_count': error_count,
                'operator_id': log.operator_id,
                'operator_name': log.operator_name or '',
                'created_at': log.created_at.strftime('%Y-%m-%d %H:%M:%S') if log.created_at else ''
            })

        return jsonify({
            'success': True,
            'logs': result_logs,
            'total': len(all_logs),
            'stats': {
                'total_records': len(all_logs),
                'total_customers': stats_total_customers,
                'total_rows': stats_total_rows,
                'success_rate': stats_success_rate
            }
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500


@import_logs_bp.route('/api/cleaner/import-logs/<batch_code>/details', methods=['GET'])
def get_import_log_details(batch_code):
    """查询某次导入的行详情（优先 import_log_details 表，降级到 leads 表）"""
    batch = db.session.execute(db.text( "SELECT source_type FROM import_batches WHERE batch_code=:bc"), {"bc": batch_code}).fetchone()
    source_type = batch.source_type if batch else 'excel'
    try:
        print(f"查询详情: {batch_code}")
        result = db.session.execute(
            db.text(f"SELECT * FROM import_log_details WHERE batch_code = :bc ORDER BY row_num"),
            {"bc": batch_code}
        ).fetchall()

        if result:
            rows = [{
                'row_num': r.row_num,
                'status': r.status or 'imported',
                'name': r.name or '',
                'email': r.email or '',
                'company': r.company or '',
                'phone': r.phone or '',
                'mobile': r.mobile or '',
                'country': r.country or '',
                'city': r.city or '',
                'address': r.address or '',
                'website': r.website or '',
                'industry': r.industry or '',
                'channel': r.channel or '',
                'tags': r.tags or '',
                'product': r.product or '',
                'title': r.title or '',
                'notes': r.notes or '',
                'nickname': r.nickname or '',
                'fax': r.fax or '',
                'whatsapp': r.whatsapp or '',
                'birthday': r.birthday or '',
                'linkedin': r.linkedin or '',
                'facebook': r.facebook or '',
                'twitter': r.twitter or '',
                'instagram': r.instagram or '',
                'error_message': r.error_message or '',
                # 海关字段
                'hs_code': getattr(r, 'hs_code', '') or '',
                'supplier': getattr(r, 'supplier', '') or '',
                'origin_country': getattr(r, 'origin_country', '') or '',
                'trade_type': getattr(r, 'trade_type', '') or '',
                'quantity': getattr(r, 'quantity', '') or '',
                'amount': getattr(r, 'amount', '') or '',
                'weight': getattr(r, 'weight', '') or '',
                'trade_date': getattr(r, 'trade_date', '') or '',
                'export_country': getattr(r, 'export_country', '') or '',
                'detail_info': getattr(r, 'detail_info', '') or ''
            } for r in result]
            return jsonify({'success': True, 'rows': rows, 'source_type': source_type})

        # 降级从 Lead 表查
        leads = Lead.query.filter_by(import_batch=batch_code).order_by(Lead.id).all()
        rows = [{
            'row_num': i, 'status': 'error' if lead.email_status == 'invalid' else 'imported',
            'name': lead.name or '', 'email': lead.email or '',
            'company': lead.company or '', 'phone': lead.phone or '',
            'mobile': lead.mobile or '', 'country': lead.country or '',
            'city': lead.city or '', 'address': lead.address or '',
            'website': lead.website or '', 'industry': lead.industry or '',
            'channel': lead.channel or '', 'tags': lead.tags or '',
            'product': lead.product or '', 'title': lead.title or '',
            'notes': lead.notes or '', 'error_message': lead.data_quality or ''
        } for i, lead in enumerate(leads, 1)]

        return jsonify({'success': True, 'rows': rows, 'source_type': source_type})
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500


@import_logs_bp.route('/api/cleaner/import-logs/<batch_code>/export', methods=['GET'])
def export_import_log(batch_code):
    """导出某次导入的 Excel 报告"""
    try:
        batch = ImportBatch.query.filter_by(batch_code=batch_code).first()
        if not batch:
            return jsonify({'success': False, 'message': '记录不存在'}), 404

        # 从 import_log_details 表查详情
        details = ImportLogDetail.query.filter_by(batch_code=batch_code).order_by(ImportLogDetail.row_num).all()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '导入详情'

        ws['A1'] = '导入报告'
        ws['A2'] = f'文件名: {batch.file_name or "未知"}'
        ws['A3'] = f'导入时间: {batch.created_at.strftime("%Y-%m-%d %H:%M:%S") if batch.created_at else ""}'
        ws['A4'] = f'总条数: {batch.total_count or 0}'
        ws['A5'] = f'成功: {batch.success_count or 0}'
        ws['A6'] = f'跳过: {batch.skip_count or 0}'

        # 根据渠道确定列
        channel = batch.source_type or 'excel'
        
        if channel == 'card':
            fields = ['row_num', 'status', 'channel', 'nickname', 'company', 'title', 'email', 'phone', 'mobile', 'whatsapp', 'website', 'address']
            headers = ['行号', '状态', '渠道', '昵称', '公司', '职位', '邮箱', '电话', '手机', 'WhatsApp', '网站', '地址']
        elif channel in ['instagram', 'whatsapp', 'facebook', 'linkedin']:
            fields = ['row_num', 'status', 'nickname', 'company', 'email', 'phone', 'whatsapp', 'website']
            headers = ['行号', '状态', '昵称', '公司', '邮箱', '电话', 'WhatsApp', '网站']
        else:
            fields = ['row_num', 'status', 'channel', 'name', 'nickname', 'company', 'title', 'email', 'phone', 'mobile', 'whatsapp', 'website', 'address', 'country', 'city', 'industry', 'tags', 'product', 'notes', 'fax', 'error_message']
            headers = ['行号', '状态', '渠道', '姓名', '昵称', '公司', '职位', '邮箱', '电话', '手机', 'WhatsApp', '网站', '地址', '国家', '城市', '行业', '标签', '产品', '备注', '传真', '错误信息']

        # 表头
        for col, header in enumerate(headers, 1):
            ws.cell(row=8, column=col, value=header)

        # 数据行
        status_map = {'success': '已导入', 'duplicate': '重复', 'error': '错误'}
        
        for i, detail in enumerate(details, 1):
            for col, field in enumerate(fields, 1):
                if field == 'row_num':
                    val = detail.row_num or i
                elif field == 'status':
                    val = status_map.get(detail.status, detail.status or '')
                else:
                    val = getattr(detail, field, '') or ''
                ws.cell(row=8 + i, column=col, value=val)

        output = BytesIO()
        wb.save(output)
        output.seek(0)

        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f'导入报告_{batch_code}.xlsx'
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({'success': False, 'message': str(e)}), 500
