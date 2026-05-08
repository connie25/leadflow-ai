# 智能客获系统 - 邮件发送服务部署指南

## 1. 环境准备

```bash
# 安装依赖
pip install -r requirements_email.txt

# 设置环境变量
export SMTP_PASSWORD="你的SMTP密码"
export SECRET_KEY="你的密钥"
export DATABASE_URL="sqlite:///email_service.db"  # 或 MySQL/PostgreSQL
```

## 2. 启动服务

### 开发环境
```bash
python email_service.py
```

### 生产环境 (Gunicorn)
```bash
gunicorn -w 4 -b 0.0.0.0:5000 email_service:app
```

### 使用 Supervisor 管理
```ini
# /etc/supervisor/conf.d/email_service.conf
[program:email_service]
command=/path/to/venv/bin/gunicorn -w 4 -b 127.0.0.1:5000 email_service:app
directory=/path/to/app
user=www-data
autostart=true
autorestart=true
stderr_logfile=/var/log/email_service.err.log
stdout_logfile=/var/log/email_service.out.log
```

## 3. Nginx 反向代理

```nginx
# /etc/nginx/sites-available/email_service
server {
    listen 80;
    server_name api.mymailbot.top;

    location /api/email {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

## 4. API 接口说明

### 4.1 发件账户

**获取发件人列表**
```
GET /api/email/senders
```

**创建发件账户**
```
POST /api/email/senders
Content-Type: application/json

{
    "key": "sean",
    "name": "Sean",
    "email": "sales@eztrackgps.com",
    "smtp_server": "smtp.exmail.qq.com",
    "smtp_port": 465,
    "username": "sales@eztrackgps.com",
    "password": "your_password",
    "use_ssl": true
}
```

**测试SMTP连接**
```
POST /api/email/senders/sean/test
```

### 4.2 邮件模板

**获取模板列表**
```
GET /api/email/templates
```

**创建模板**
```
POST /api/email/templates
Content-Type: application/json

{
    "name": "初次联系模板",
    "subject": "Partnership Opportunity - {{company}}",
    "body": "Dear {{nickname}},\n\nI hope this email finds you well...",
    "body_type": "plain"
}
```

**占位符说明**
- `{{nickname}}` - 收件人昵称
- `{{name}}` - 收件人姓名
- `{{company}}` - 公司名称
- `{{email}}` - 收件人邮箱
- `{{date}}` - 当前日期

### 4.3 单封发送

```
POST /api/email/send
Content-Type: application/json

{
    "sender": "sean",
    "to_email": "client@company.com",
    "subject": "Hello {{nickname}}",
    "body": "Dear {{nickname}},\n\nThank you for your interest...",
    "nickname": "John",
    "company": "ABC Corp",
    "cc": "manager@company.com"
}
```

### 4.4 批量发送

**步骤1：上传收件人名单**
```
POST /api/email/batch/upload
Content-Type: multipart/form-data

file: recipients.xlsx
```

Excel 文件格式:
| email | nickname | company |
|-------|----------|---------|
| john@example.com | John | ABC Inc |
| jane@company.com | Jane | XYZ Corp |

**步骤2：测试发送（仅第一行）**
```
POST /api/email/batch/test
Content-Type: application/json

{
    "sender": "sean",
    "template_id": 1,
    "recipients": [
        {"email": "john@example.com", "nickname": "John", "company": "ABC"}
    ]
}
```

**步骤3：开始批量发送**
```
POST /api/email/batch/start
Content-Type: application/json

{
    "sender": "sean",
    "template_id": 1,
    "batch_name": "Q1 Campaign",
    "recipients": [
        {"email": "john@example.com", "nickname": "John", "company": "ABC"},
        {"email": "jane@company.com", "nickname": "Jane", "company": "XYZ"}
    ]
}
```

**获取任务状态**
```
GET /api/email/batch/{task_uuid}/status

Response:
{
    "success": true,
    "data": {
        "uuid": "xxx",
        "status": "running",
        "progress": 45.5,
        "total_count": 100,
        "success_count": 45,
        "failed_count": 0,
        "current_index": 45
    }
}
```

**取消任务**
```
POST /api/email/batch/{task_uuid}/cancel
```

**重试失败邮件**
```
POST /api/email/batch/{task_uuid}/retry-failed
```

### 4.5 发送历史

```
GET /api/email/history?page=1&per_page=20&type=single&status=success
```

### 4.6 统计数据

```
GET /api/email/stats

Response:
{
    "success": true,
    "data": {
        "total_sent": 1250,
        "total_success": 1180,
        "total_failed": 70,
        "success_rate": 94.4,
        "today_sent": 50,
        "today_success": 48,
        "templates_count": 5,
        "pending_tasks": 1
    }
}
```

## 5. 前端集成示例

```javascript
// 单封发送
async function sendEmail(data) {
    const response = await fetch('/api/email/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    });
    return response.json();
}

// 上传Excel
async function uploadRecipients(file) {
    const formData = new FormData();
    formData.append('file', file);
    
    const response = await fetch('/api/email/batch/upload', {
        method: 'POST',
        body: formData
    });
    return response.json();
}

// 轮询批量任务状态
async function pollBatchStatus(taskUuid) {
    const response = await fetch(`/api/email/batch/${taskUuid}/status`);
    const result = await response.json();
    
    if (result.data.status === 'running') {
        // 更新进度条
        updateProgress(result.data.progress);
        // 继续轮询
        setTimeout(() => pollBatchStatus(taskUuid), 2000);
    } else {
        // 完成
        showResult(result.data);
    }
}
```

## 6. 常见SMTP配置

### 腾讯企业邮箱
```
smtp_server: smtp.exmail.qq.com
smtp_port: 465
use_ssl: true
```

### 阿里企业邮箱
```
smtp_server: smtp.mxhichina.com
smtp_port: 465
use_ssl: true
```

### Gmail
```
smtp_server: smtp.gmail.com
smtp_port: 587
use_ssl: false (使用STARTTLS)
```

### 163邮箱
```
smtp_server: smtp.163.com
smtp_port: 465
use_ssl: true
```

## 7. 注意事项

1. **发送频率限制**: 默认每封邮件间隔3秒，避免被判为垃圾邮件
2. **每日限额**: 根据SMTP服务商限制设置 `daily_limit`
3. **密码安全**: 生产环境使用环境变量存储密码，不要硬编码
4. **数据库备份**: 定期备份 `email_service.db`
5. **日志监控**: 关注发送失败率，及时处理问题账户

## 8. 故障排除

| 错误 | 原因 | 解决方案 |
|------|------|----------|
| SMTP认证失败 | 密码错误或未开启SMTP | 检查密码，开启SMTP服务 |
| 收件人被拒绝 | 邮箱格式错误 | 验证邮箱格式 |
| 连接超时 | 网络问题或端口被封 | 检查防火墙，尝试其他端口 |
| 被判为垃圾邮件 | 发送频率过高 | 增加发送间隔 |

├── app.py                    ← 精简后的主入口
├── models.py                 ← 不动
└── routes/
    ├── __init__.py           ← register_blueprints() 统一注册
    ├── utils.py              ← 公共工具：Excel解析、数据清洗、常量
    ├── cleaner.py            ← 清洗流程：上传→预览→导入
    ├── leads.py              ← 线索池：查询/验证/转化/去重
    ├── customers.py          ← 正式客户列表（Contact表）
    └── import_logs.py        ← 导入历史：列表/行详情/导出报告



setting-api

**接口清单：**

| 接口                                       | 说明                                 |
| ------------------------------------------ | ------------------------------------ |
| `GET /api/settings/api-configs`            | 获取所有 API 配置（出现 404 的那个） |
| `POST /api/settings/api-configs`           | 批量保存配置                         |
| `PUT /api/settings/api-configs/<key>`      | 更新单个配置                         |
| `POST /api/settings/api-configs/test`      | 测试 API Key 格式                    |
| `GET/POST /api/settings/email-accounts`    | 邮件账户列表/新增                    |
| `DELETE /api/settings/email-accounts/<id>` | 删除邮件账户                         |
| `GET/POST /api/settings/account`           | 账户信息读写                         |
| `POST /api/settings/account/password`      | 修改密码                             |
| `POST /api/settings/database/test`         | 测试数据库连接                       |
| `GET /api/settings/database/stats`         | 数据库统计（leads/contacts 数量      |

列表：`GET /api/settings/api-configs`

新增：`POST /api/settings/api-configs`，body 传完整字段

编辑：`PUT /api/settings/api-configs/3`，body 传修改后的字段

删除：`DELETE /api/settings/api-configs/3



app.py注册了蓝图，在init文件要注册路由