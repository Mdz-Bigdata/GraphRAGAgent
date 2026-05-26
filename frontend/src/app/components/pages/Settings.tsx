import React, { useEffect, useState } from 'react';
import { useAppState } from '../../store';
import { api } from '../../api';
import { RefreshCw, CheckCircle, XCircle, Key, Server, HardDrive, Cpu } from 'lucide-react';

interface ComponentStatus {
  status: string;
  path?: string;
  exists?: boolean;
  base_url?: string;
  key_configured?: boolean;
  kg_nodes_exists?: boolean;
  kg_edges_exists?: boolean;
  uploads_dir_exists?: boolean;
}

interface HealthData {
  status: string;
  version: string;
  uptime_seconds: number;
  components: {
    mineru_venv: ComponentStatus;
    langextract_venv: ComponentStatus;
    deepseek_api: ComponentStatus;
    storage: ComponentStatus;
  };
}

export function Settings() {
  const { health } = useAppState();
  const [healthDetail, setHealthDetail] = useState<HealthData | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchHealth = async () => {
    setLoading(true);
    try {
      const data = await api.getHealth();
      setHealthDetail(data as unknown as HealthData);
    } catch {
      setHealthDetail(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchHealth();
  }, []);

  const formatUptime = (seconds: number) => {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return `${h}h ${m}m ${s}s`;
  };

  const statusIcon = (status: string) =>
    status === 'ok' ? (
      <CheckCircle size={16} style={{ color: 'var(--green)' }} />
    ) : (
      <XCircle size={16} style={{ color: 'var(--red)' }} />
    );

  const components = healthDetail?.components;

  return (
    <div className="p-6" style={{ maxWidth: 900, margin: '0 auto' }}>
      <div className="flex items-center justify-between mb-6">
        <h1 style={{ color: 'var(--text-1)', fontSize: 20, fontWeight: 600 }}>系统设置</h1>
        <button
          onClick={fetchHealth}
          className="flex items-center gap-2 px-3 py-2 rounded-md cursor-pointer"
          style={{
            background: 'var(--bg-s2)',
            border: '1px solid var(--border-main)',
            color: 'var(--text-2)',
            fontSize: 13,
          }}
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> 刷新状态
        </button>
      </div>

      {healthDetail && (
        <div
          className="rounded-lg p-4 mb-6"
          style={{
            background: healthDetail.status === 'healthy' ? 'rgba(35,134,54,0.08)' : 'rgba(210,153,34,0.08)',
            border: `1px solid ${healthDetail.status === 'healthy' ? 'var(--green)' : 'var(--yellow)'}`,
          }}
        >
          <div className="flex items-center gap-3">
            {statusIcon(healthDetail.status === 'healthy' ? 'ok' : 'error')}
            <span style={{ color: 'var(--text-1)', fontWeight: 600 }}>
              系统状态：{healthDetail.status === 'healthy' ? '健康' : '降级'}
            </span>
            <span style={{ color: 'var(--text-3)', fontSize: 13, marginLeft: 'auto' }}>
              版本 {healthDetail.version} · 运行 {formatUptime(healthDetail.uptime_seconds)}
            </span>
          </div>
        </div>
      )}

      <div className="grid gap-4">
        {[
          {
            icon: Cpu,
            title: 'MinerU 文档解析',
            comp: components?.mineru_venv,
            details: components?.mineru_venv?.path
              ? `路径: ${components.mineru_venv.path}`
              : '未配置',
          },
          {
            icon: Server,
            title: 'LangExtract 实体抽取',
            comp: components?.langextract_venv,
            details: components?.langextract_venv?.path
              ? `Python: ${components.langextract_venv.path}`
              : '未安装',
          },
          {
            icon: Key,
            title: 'DeepSeek API',
            comp: components?.deepseek_api,
            details: components?.deepseek_api
              ? `Base URL: ${components.deepseek_api.base_url} · Key: ${components.deepseek_api.key_configured ? '已配置' : '未配置'}`
              : '',
          },
          {
            icon: HardDrive,
            title: '数据存储',
            comp: components?.storage,
            details: components?.storage
              ? `KG节点: ${components.storage.kg_nodes_exists ? '✓' : '✗'} · KG边: ${components.storage.kg_edges_exists ? '✓' : '✗'} · 上传目录: ${components.storage.uploads_dir_exists ? '✓' : '✗'}`
              : '',
          },
        ].map(item => (
          <div
            key={item.title}
            className="rounded-lg p-4"
            style={{ background: 'var(--bg-s1)', border: '1px solid var(--border-main)' }}
          >
            <div className="flex items-center gap-3 mb-2">
              <item.icon size={18} style={{ color: 'var(--blue)' }} />
              <span style={{ color: 'var(--text-1)', fontWeight: 500, fontSize: 15 }}>{item.title}</span>
              <span className="ml-auto">{item.comp ? statusIcon(item.comp.status) : null}</span>
            </div>
            <div style={{ color: 'var(--text-3)', fontSize: 13, paddingLeft: 30 }}>{item.details}</div>
          </div>
        ))}
      </div>

      <div
        className="rounded-lg p-4 mt-6"
        style={{ background: 'var(--bg-s1)', border: '1px solid var(--border-main)' }}
      >
        <h2 style={{ color: 'var(--text-1)', fontSize: 15, fontWeight: 600, marginBottom: 12 }}>
          配置说明
        </h2>
        <div className="flex flex-col gap-2" style={{ color: 'var(--text-3)', fontSize: 13, lineHeight: 1.8 }}>
          <p>• 编辑 <code style={{ color: 'var(--blue)' }}>backend/.env</code> 文件配置 API Key 和服务地址</p>
          <p>• <code style={{ color: 'var(--blue)' }}>DEEPSEEK_API_KEY</code> — DeepSeek API 密钥（必填）</p>
          <p>• <code style={{ color: 'var(--blue)' }}>DEEPSEEK_BASE_URL</code> — DeepSeek API 地址（默认 https://api.deepseek.com）</p>
          <p>• <code style={{ color: 'var(--blue)' }}>MINERU_API_TOKEN</code> — MinerU Cloud API Token（用于文档解析）</p>
          <p>• 修改配置后需重启后端服务生效</p>
        </div>
      </div>
    </div>
  );
}
