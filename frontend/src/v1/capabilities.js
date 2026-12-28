// 仅映射工作台已支持的能力。旧服务仍通过会话响应头提供开关。
const features = [
  'validation-runs', 'abaqus-odb',
  'assistant', 'assistant-receipts', 'object-transactions', 'analysis-bench', 'analysis-trials', 'document-pdf', 'cleanup', 'kit', 'archive', 'recovery', 'step-edit', 'step-replay', 'topology-mapping',
  'mesh', 'mesh-plans', 'mesh-quality', 'balanced-mesh', 'graded-mesh', 'material-library',
  'mechanics', 'mechanics-v2', 'mechanics-v3', 'mechanics-v4', 'connectors',
  'contact', 'models', 'model-batches', 'job-browser', 'job-summaries', 'model-summaries', 'deck-summaries', 'deck-extraction', 'model-reports', 'model-extraction', 'model-stress', 'mesh-extraction',
  'object-history', 'object-patch', 'scheduler', 'scheduler-resources', 'restart-drill', 'job-cancel', 'job-stop', 'job-logs', 'job-live-logs', 'job-log-export',
  'session-patch', 'session-events', 'project-activity', 'blob-chunks', 'session-receipts',
]

export async function readCapabilities(headers, workspace) {
  const version = headers.get('X-VE-Capabilities')
  let catalog
  if (version === '1') {
    const response = await fetch('/api/personal/capabilities', {
      cache: 'no-store', headers: {'X-VE-Workspace': workspace},
    })
    if (!response.ok || response.headers.get('X-VE-Workspace') !== workspace) {
      throw Error('无法核对本机工作区能力，请重新打开。')
    }
    catalog = await response.json()
    if (catalog?.schema_version !== 1 || !catalog.features ||
        !Array.isArray(catalog.replay_sources) || !catalog.replay_sources.every(s => typeof s === 'string') ||
        !(catalog.deck === null || typeof catalog.deck === 'string')) {
      throw Error('本机服务能力清单无效，请检查服务版本。')
    }
  }
  const result = {
    desktop: catalog?.desktop === true,
    platform: catalog?.platform,
    unavailable: Array.isArray(catalog?.unavailable) ? catalog.unavailable : [],
    deck: catalog ? catalog.deck : headers.get('X-VE-Deck'),
    replaySources: catalog ? catalog.replay_sources : (headers.get('X-VE-Replay-Sources') || '').split(',').filter(Boolean),
  }
  for (const name of features) {
    const field = name === 'session-patch' ? 'supportsPatch'
      : 'has' + name.split('-').map(word => word[0].toUpperCase() + word.slice(1)).join('')
    result[field] = catalog ? catalog.features[name]?.available === true : headers.get('X-VE-' + name) === '1'
  }
  return result
}
