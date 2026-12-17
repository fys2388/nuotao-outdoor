/**
 * Batch operation list (Phase 1-B3-D, D-3).
 *
 * Server-driven paging and status filtering: the endpoint accepts
 * `page`/`page_size`/`status`, so the table never filters a loaded array. Loading,
 * empty and error states are all explicit, and the counts shown are the ones the
 * backend reports for the operation rather than a client-side recount.
 */
import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Badge,
  Button,
  Card,
  Empty,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ReloadOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client'
import {
  listBatchOperations,
  type BatchOperation,
  type BatchOperationList,
  type BatchOperationStatus,
} from '../api/oms'

const { Title, Text } = Typography

const PAGE_SIZE = 20

const STATUS_OPTIONS: Array<{ value: BatchOperationStatus; label: string }> = [
  { value: 'running', label: '执行中' },
  { value: 'completed', label: '已完成' },
  { value: 'aborted', label: '已中止' },
]

const STATUS_TAG: Record<BatchOperationStatus, { color: string; label: string }> = {
  running: { color: 'processing', label: '执行中' },
  completed: { color: 'green', label: '已完成' },
  aborted: { color: 'red', label: '已中止' },
}

export default function OmsBatchOperationsPage() {
  const navigate = useNavigate()
  const [data, setData] = useState<BatchOperationList | null>(null)
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState<BatchOperationStatus | undefined>()
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await listBatchOperations({
        status,
        page,
        page_size: PAGE_SIZE,
      })
      setData(result)
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setError('无权查看批次记录（需要 oms.order.batch.status 权限）')
      } else {
        setError(err instanceof Error ? err.message : '加载批次记录失败')
      }
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [page, status])

  useEffect(() => {
    void load()
  }, [load])

  const columns: ColumnsType<BatchOperation> = [
    {
      title: '批次',
      dataIndex: 'batch_id',
      render: (batchId: string, row) => (
        <Space direction="vertical" size={0}>
          <Text code style={{ fontSize: 12 }}>
            {batchId}
          </Text>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {row.dimension} → {row.target_status}
          </Text>
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (value: BatchOperationStatus) => (
        <Tag color={STATUS_TAG[value].color}>{STATUS_TAG[value].label}</Tag>
      ),
    },
    {
      title: '总数',
      dataIndex: 'total',
      width: 70,
    },
    {
      title: '成功',
      dataIndex: 'succeeded',
      width: 70,
    },
    {
      title: '失败',
      dataIndex: 'failed',
      width: 70,
    },
    {
      title: '结果未知',
      dataIndex: 'uncertain',
      width: 90,
      render: (value: number) =>
        value > 0 ? <Text type="warning">{value}</Text> : 0,
    },
    {
      title: '未执行',
      dataIndex: 'not_executed',
      width: 80,
    },
    {
      title: '可重提',
      dataIndex: 'retryable_count',
      width: 80,
      render: (value: number) => (value > 0 ? <Badge count={value} color="orange" /> : '—'),
    },
    {
      title: '重提次数',
      dataIndex: 'children',
      width: 90,
      render: (children: BatchOperation['children']) => children.length,
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 160,
      render: (value: string) => dayjs(value).format('YYYY-MM-DD HH:mm:ss'),
    },
    {
      title: '操作',
      width: 90,
      render: (_, row) => (
        <Button
          type="link"
          size="small"
          onClick={() => navigate(`/oms/batches/${row.operation_id}`)}
        >
          详情
        </Button>
      ),
    },
  ]

  return (
    <Card>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Space wrap align="center" style={{ justifyContent: 'space-between', width: '100%' }}>
          <Space wrap>
            <Title level={4} style={{ margin: 0 }}>
              批次记录
            </Title>
            {data ? <Badge count={data.total} showZero color="blue" /> : null}
          </Space>
          <Space wrap>
            <Select
              allowClear
              placeholder="批次状态"
              style={{ width: 140 }}
              options={STATUS_OPTIONS}
              value={status}
              onChange={(value) => {
                setPage(1)
                setStatus(value)
              }}
            />
            <Button icon={<ReloadOutlined />} onClick={() => void load()}>
              刷新
            </Button>
          </Space>
        </Space>

        {error ? <Alert type="error" showIcon message={error} /> : null}

        <Table
          rowKey="operation_id"
          size="middle"
          loading={loading}
          columns={columns}
          dataSource={data?.items ?? []}
          scroll={{ x: 1100 }}
          locale={{
            emptyText: error ? (
              <Empty description="加载失败，请重试" />
            ) : (
              <Empty description="暂无批次记录" />
            ),
          }}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total: data?.total ?? 0,
            showSizeChanger: false,
            onChange: (next) => setPage(next),
          }}
        />
      </Space>
    </Card>
  )
}
