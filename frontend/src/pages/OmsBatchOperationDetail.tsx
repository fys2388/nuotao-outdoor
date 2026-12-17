/**
 * Batch operation detail (Phase 1-B3-D, D-3 and D-4).
 *
 * Two things this page refuses to do:
 *
 * - filter items in the browser. Paging and the outcome filter are query
 *   parameters, so what the operator sees is what the backend returned for that
 *   page, not a slice of whatever happened to be loaded (D-16).
 * - pretend an export succeeded. A 403, a 409 or the 413 row-limit answer are
 *   shown as failures with the reason, and the download only starts from a real
 *   2xx response (D-18).
 *
 * `uncertain` items never offer a retry: the backend refuses them, and offering
 * the action here would invite an operator to try to get around that.
 */
import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import { useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import {
  BATCH_ERROR_CODES,
  batchErrorCode,
  downloadBatchOperationCsv,
  getBatchOperation,
  listBatchOperationItems,
  retryFailedItems,
  type BatchOperation,
  type BatchOperationItem,
  type BatchOperationItemList,
  type BatchOperationItemOutcome,
} from '../api/oms'

const { Title, Text } = Typography

const ITEM_PAGE_SIZE = 20

const OUTCOME_OPTIONS: Array<{ value: BatchOperationItemOutcome; label: string }> = [
  { value: 'succeeded', label: '成功' },
  { value: 'failed', label: '失败' },
  { value: 'uncertain', label: '结果未知' },
  { value: 'skipped', label: '跳过' },
  { value: 'not_executed', label: '未执行' },
  { value: 'pending', label: '进行中' },
]

const OUTCOME_TAG: Record<BatchOperationItemOutcome, { color: string; label: string }> = {
  pending: { color: 'processing', label: '进行中' },
  succeeded: { color: 'green', label: '成功' },
  failed: { color: 'red', label: '失败' },
  uncertain: { color: 'orange', label: '结果未知' },
  skipped: { color: 'default', label: '跳过' },
  not_executed: { color: 'default', label: '未执行' },
}

const STATUS_TAG: Record<string, { color: string; label: string }> = {
  running: { color: 'processing', label: '执行中' },
  completed: { color: 'green', label: '已完成' },
  aborted: { color: 'red', label: '已中止' },
}

function newRetryKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `ui-retry-${crypto.randomUUID()}`
  }
  return `ui-retry-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

export default function OmsBatchOperationDetailPage() {
  const { operationId } = useParams<{ operationId: string }>()
  const navigate = useNavigate()

  const [operation, setOperation] = useState<BatchOperation | null>(null)
  const [operationError, setOperationError] = useState<string | null>(null)
  const [loadingOperation, setLoadingOperation] = useState(false)

  const [items, setItems] = useState<BatchOperationItemList | null>(null)
  const [itemsError, setItemsError] = useState<string | null>(null)
  const [loadingItems, setLoadingItems] = useState(false)
  const [itemPage, setItemPage] = useState(1)
  const [outcome, setOutcome] = useState<BatchOperationItemOutcome | undefined>()

  const [selectedItemIds, setSelectedItemIds] = useState<string[]>([])
  const [retrying, setRetrying] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)

  const loadOperation = useCallback(async () => {
    if (!operationId) {
      return
    }
    setLoadingOperation(true)
    setOperationError(null)
    try {
      setOperation(await getBatchOperation(operationId))
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setOperationError('批次不存在，或不属于当前 Workspace')
      } else if (err instanceof ApiError && err.status === 403) {
        setOperationError('无权查看该批次（需要 oms.order.batch.status 权限）')
      } else {
        setOperationError(err instanceof Error ? err.message : '加载批次详情失败')
      }
      setOperation(null)
    } finally {
      setLoadingOperation(false)
    }
  }, [operationId])

  const loadItems = useCallback(async () => {
    if (!operationId) {
      return
    }
    setLoadingItems(true)
    setItemsError(null)
    try {
      setItems(
        await listBatchOperationItems(operationId, {
          outcome,
          page: itemPage,
          page_size: ITEM_PAGE_SIZE,
        }),
      )
    } catch (err) {
      setItemsError(err instanceof Error ? err.message : '加载逐笔记录失败')
      setItems(null)
    } finally {
      setLoadingItems(false)
    }
  }, [itemPage, operationId, outcome])

  useEffect(() => {
    void loadOperation()
  }, [loadOperation])

  useEffect(() => {
    void loadItems()
  }, [loadItems])


  const handleExport = useCallback(async () => {
    if (!operationId) {
      return
    }
    setExporting(true)
    setExportError(null)
    try {
      const { blob, filename } = await downloadBatchOperationCsv(operationId)
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      message.success(`已导出 ${filename}`)
    } catch (err) {
      const code = batchErrorCode(err)
      if (code === BATCH_ERROR_CODES.operationNotCompleted) {
        setExportError('批次仍在执行中，完成或中止后才能导出。')
      } else if (code === BATCH_ERROR_CODES.exportLimitExceeded) {
        setExportError('批次超出导出上限（10,000 行），无法导出。')
      } else if (err instanceof ApiError && err.status === 403) {
        setExportError('无导出权限（需要 oms.order.batch.status 与 oms.order.export）。')
      } else if (err instanceof ApiError && err.status === 404) {
        setExportError('批次不存在，或不属于当前 Workspace。')
      } else {
        setExportError(err instanceof Error ? err.message : '导出失败')
      }
    } finally {
      setExporting(false)
    }
  }, [operationId])

  const handleRetry = useCallback(async () => {
    if (!operationId || !operation) {
      return
    }
    setRetrying(true)
    try {
      const response = await retryFailedItems(operationId, {
        // Required by the backend: a retry is its own request identity.
        new_batch_key: newRetryKey(),
        item_ids: selectedItemIds.length > 0 ? selectedItemIds : undefined,
      })
      message.success(
        `重提完成：成功 ${response.succeeded}，失败 ${response.failed}，结果未知 ${response.uncertain}`,
      )
      setSelectedItemIds([])
      await Promise.all([loadOperation(), loadItems()])
      if (response.operation_id) {
        navigate(`/oms/batches/${response.operation_id}`)
      }
    } catch (err) {
      const code = batchErrorCode(err)
      if (code === BATCH_ERROR_CODES.nothingToRetry) {
        message.warning('没有可重提的失败项（uncertain 必须先人工核实）。')
      } else if (code === BATCH_ERROR_CODES.itemNotInOperation) {
        message.error('所选记录不属于该批次。')
      } else if (code && code.startsWith(BATCH_ERROR_CODES.itemNotRetryable)) {
        message.error('所选记录中包含不可重提项，请取消勾选后重试。')
      } else if (code === BATCH_ERROR_CODES.retryRequiresNewBatchKey) {
        message.error('重提必须使用新的批次标识，请重试。')
      } else if (err instanceof ApiError) {
        message.error(`重提失败：${err.message}`)
      } else {
        message.error('重提失败')
      }
    } finally {
      setRetrying(false)
    }
  }, [loadItems, loadOperation, navigate, operation, operationId, selectedItemIds])

  const columns: ColumnsType<BatchOperationItem> = [
    {
      title: '订单',
      dataIndex: 'order_id',
      render: (value: string) => <Text style={{ fontSize: 12 }}>{value}</Text>,
    },
    {
      title: '结果',
      dataIndex: 'outcome',
      width: 100,
      render: (value: BatchOperationItemOutcome) => (
        <Tag color={OUTCOME_TAG[value].color}>{OUTCOME_TAG[value].label}</Tag>
      ),
    },
    {
      title: '状态变化',
      width: 180,
      render: (_, row) =>
        row.from_status || row.to_status
          ? `${row.from_status ?? '—'} → ${row.to_status ?? '—'}`
          : '—',
    },
    {
      title: '错误码',
      dataIndex: 'error_code',
      render: (value: string | null) => value ?? '—',
    },
    {
      title: 'HTTP',
      dataIndex: 'http_status',
      width: 80,
      render: (value: number | null) => value ?? '—',
    },
    {
      title: '可重提',
      width: 100,
      render: (_, row) => {
        // `uncertain` never offers a retry entry point (D-15).
        if (row.outcome === 'uncertain') {
          return <Text type="warning">需人工核实</Text>
        }
        return row.outcome === 'failed' && row.retryable ? '是' : '否'
      },
    },
    {
      title: '时间',
      dataIndex: 'created_at',
      width: 160,
      render: (value: string) => dayjs(value).format('YYYY-MM-DD HH:mm:ss'),
    },
  ]

  const exportDisabled =
    operation === null || operation.status === 'running' || exporting

  return (
    <Card loading={loadingOperation}>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Space wrap align="center" style={{ justifyContent: 'space-between', width: '100%' }}>
          <Space wrap>
            <Button type="link" onClick={() => navigate('/oms/batches')}>
              ← 返回批次列表
            </Button>
            <Title level={4} style={{ margin: 0 }}>
              批次详情
            </Title>
            {operation ? (
              <Tag color={STATUS_TAG[operation.status]?.color}>
                {STATUS_TAG[operation.status]?.label ?? operation.status}
              </Tag>
            ) : null}
          </Space>
          <Space wrap>
            <Button icon={<ReloadOutlined />} onClick={() => void loadOperation()}>
              刷新
            </Button>
            <Button
              type="primary"
              icon={<DownloadOutlined />}
              loading={exporting}
              disabled={exportDisabled}
              onClick={() => void handleExport()}
            >
              导出 CSV
            </Button>
          </Space>
        </Space>

        {operationError ? <Alert type="error" showIcon message={operationError} /> : null}

        {operation?.status === 'running' ? (
          <Alert
            type="info"
            showIcon
            message="批次仍在执行中，完成后才能导出"
          />
        ) : null}

        {exportError ? (
          <Alert type="error" showIcon message={exportError} closable />
        ) : null}

        {operation?.status === 'aborted' ? (
          <Alert
            type="error"
            showIcon
            message="批次已中止"
            description={`中止原因：${operation.abort_reason ?? '未提供'}`}
          />
        ) : null}

        {operation ? (
          <Descriptions column={4} size="small" bordered>
            <Descriptions.Item label="批次标识" span={2}>
              <Text code>{operation.batch_id}</Text>
            </Descriptions.Item>
            <Descriptions.Item label="维度">
              {operation.dimension} → {operation.target_status}
            </Descriptions.Item>
            <Descriptions.Item label="操作者">
              {operation.actor_id}（{operation.actor_type}）
            </Descriptions.Item>
            <Descriptions.Item label="总数">{operation.total}</Descriptions.Item>
            <Descriptions.Item label="成功">{operation.succeeded}</Descriptions.Item>
            <Descriptions.Item label="失败">{operation.failed}</Descriptions.Item>
            <Descriptions.Item label="结果未知">
              {operation.uncertain > 0 ? (
                <Text type="warning">{operation.uncertain}</Text>
              ) : (
                0
              )}
            </Descriptions.Item>
            <Descriptions.Item label="跳过">{operation.skipped}</Descriptions.Item>
            <Descriptions.Item label="未执行">{operation.not_executed}</Descriptions.Item>
            <Descriptions.Item label="可重提">{operation.retryable_count}</Descriptions.Item>
            <Descriptions.Item label="创建时间">
              {dayjs(operation.created_at).format('YYYY-MM-DD HH:mm:ss')}
            </Descriptions.Item>
            <Descriptions.Item label="完成时间">
              {operation.completed_at
                ? dayjs(operation.completed_at).format('YYYY-MM-DD HH:mm:ss')
                : '—'}
            </Descriptions.Item>
          </Descriptions>
        ) : null}

        {operation && operation.children.length > 0 ? (
          <Card size="small" title="重提链">
            <Space wrap>
              {operation.children.map((child) => (
                <Button
                  key={child.operation_id}
                  size="small"
                  onClick={() => navigate(`/oms/batches/${child.operation_id}`)}
                >
                  {child.operation_id.slice(0, 8)}（
                  {STATUS_TAG[child.status]?.label ?? child.status}）
                </Button>
              ))}
            </Space>
          </Card>
        ) : null}

        {operation && operation.uncertain > 0 ? (
          <Alert
            type="warning"
            showIcon
            message={`${operation.uncertain} 笔结果未知`}
            description="这些订单的提交结果无法确认，必须先核实是否已生效，不要重复提交。"
          />
        ) : null}

        <Space wrap style={{ justifyContent: 'space-between', width: '100%' }}>
          <Space wrap>
            <Select
              allowClear
              placeholder="按结果筛选"
              style={{ width: 160 }}
              options={OUTCOME_OPTIONS}
              value={outcome}
              onChange={(value) => {
                setItemPage(1)
                setOutcome(value)
                setSelectedItemIds([])
              }}
            />
            {selectedItemIds.length > 0 ? (
              <Text type="secondary">已选 {selectedItemIds.length} 条</Text>
            ) : null}
          </Space>
          <Button
            disabled={!operation || operation.retryable_count === 0}
            loading={retrying}
            onClick={() => void handleRetry()}
          >
            {selectedItemIds.length > 0
              ? `重提选中项（${selectedItemIds.length}）`
              : '重提全部可重提项'}
          </Button>
        </Space>

        {itemsError ? <Alert type="error" showIcon message={itemsError} /> : null}

        <Table
          rowKey="item_id"
          size="middle"
          loading={loadingItems}
          columns={columns}
          dataSource={items?.items ?? []}
          scroll={{ x: 1000 }}
          rowSelection={{
            selectedRowKeys: selectedItemIds,
            getCheckboxProps: (row) => ({
              disabled: !(row.outcome === 'failed' && row.retryable),
            }),
            onChange: (keys) => setSelectedItemIds(keys as string[]),
          }}
          locale={{
            emptyText: itemsError ? (
              <Empty description="加载失败，请重试" />
            ) : (
              <Empty description="暂无逐笔记录" />
            ),
          }}
          pagination={{
            current: itemPage,
            pageSize: ITEM_PAGE_SIZE,
            total: items?.total ?? 0,
            showSizeChanger: false,
            onChange: (next) => {
              setItemPage(next)
              setSelectedItemIds([])
            },
          }}
        />

        <Text type="secondary" style={{ fontSize: 12 }}>
          逐笔记录按 order_id 升序、服务端分页返回；筛选与分页均以查询参数提交。
        </Text>
      </Space>
    </Card>
  )
}
