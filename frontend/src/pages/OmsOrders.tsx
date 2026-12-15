/**
 * Unified OMS read-only Admin page (R2-C B2-B).
 *
 * Independent page (does not modify Orders.tsx or the Admin shell). Reuses the
 * accepted B2-A backend endpoints; no client-side search that the backend does
 * not support.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Badge,
  Button,
  Card,
  DatePicker,
  Descriptions,
  Empty,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons'
import dayjs, { type Dayjs } from 'dayjs'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client'
import {
  MAX_BATCH_ITEMS,
  batchErrorCode,
  downloadOmsOrdersCsv,
  formatMoney,
  listOmsOrders,
  type OmsListParams,
  type OmsOrder,
  type OmsOrderList,
  type OmsSourceType,
} from '../api/oms'
import BatchOperationPanel from '../components/oms/BatchOperationPanel'

const { Title, Text } = Typography
const { RangePicker } = DatePicker

const PAGE_SIZE = 20

const SOURCE_LABEL: Record<OmsSourceType, string> = {
  b2c_order: 'B2C',
  b2b_order: 'B2B',
}

const STATUS_OPTIONS = [
  'created',
  'confirmed',
  'fulfilling',
  'shipped',
  'delivered',
  'cancelled',
  'refunded',
  'failed',
  'unknown',
].map((v) => ({ value: v, label: v }))

const PAYMENT_OPTIONS = [
  'unpaid',
  'partially_paid',
  'paid',
  'overdue',
  'written_off',
  'refunded',
  'failed',
  'unknown',
].map((v) => ({ value: v, label: v }))

function statusColor(status: string): string {
  switch (status) {
    case 'delivered':
    case 'paid':
      return 'green'
    case 'shipped':
    case 'fulfilling':
    case 'partially_paid':
      return 'blue'
    case 'cancelled':
    case 'failed':
      return 'red'
    case 'refunded':
      return 'orange'
    case 'overdue':
    case 'written_off':
      return 'volcano'
    case 'unknown':
      return 'default'
    default:
      return 'gold'
  }
}

function StatusTag({ value, raw, derived }: { value: string; raw: string | null; derived: boolean }) {
  return (
    <Space size={4}>
      <Tag color={statusColor(value)}>{value}</Tag>
      {derived ? <Tag bordered={false}>derived</Tag> : null}
      {raw && raw !== value ? <Text type="secondary">raw: {raw}</Text> : null}
    </Space>
  )
}

export default function OmsOrdersPage() {
  const navigate = useNavigate()
  const [data, setData] = useState<OmsOrderList | null>(null)
  const [loading, setLoading] = useState(false)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState<string | undefined>()
  const [paymentStatus, setPaymentStatus] = useState<string | undefined>()
  const [range, setRange] = useState<[Dayjs, Dayjs] | null>(null)
  const [detail, setDetail] = useState<OmsOrder | null>(null)
  const [detailOpen, setDetailOpen] = useState(false)
  const [disabled, setDisabled] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  // Selection is kept as a map keyed by the internal order id, so paging and
  // filtering cannot silently change the set: the backend needs exactly the
  // ids the operator picked (D-12).
  const [selected, setSelected] = useState<Map<string, OmsOrder>>(new Map())
  const [batchOpen, setBatchOpen] = useState(false)

  const params = useMemo<OmsListParams>(
    () => ({
      status,
      payment_status: paymentStatus,
      date_from: range ? range[0].startOf('day').toISOString() : undefined,
      date_to: range ? range[1].endOf('day').toISOString() : undefined,
      limit: PAGE_SIZE,
      offset: (page - 1) * PAGE_SIZE,
    }),
    [status, paymentStatus, range, page],
  )

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await listOmsOrders(params)
      setData(result)
      setDisabled(false)
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setDisabled(true)
        setData(null)
      } else if (err instanceof ApiError && err.status === 403) {
        setError('无权访问统一订单视图（需要 operator 角色或对应 Workspace 权限）')
        setData(null)
      } else {
        setError(err instanceof Error ? err.message : '加载统一订单失败')
        setData(null)
      }
    } finally {
      setLoading(false)
    }
  }, [params])

  useEffect(() => {
    void load()
  }, [load])

  // Only B2C orders live in the `orders` table the batch endpoint writes to.
  // A B2B row carries an id from `b2b_orders`, so selecting it would ask the
  // backend to transition an order that is not there.
  const isSelectable = useCallback((order: OmsOrder) => order.source_type === 'b2c_order', [])

  const toggleMany = useCallback(
    (records: OmsOrder[], checked: boolean) => {
      setSelected((prev) => {
        const next = new Map(prev)
        let overflow = false
        records.filter(isSelectable).forEach((order) => {
          if (!checked) {
            next.delete(order.source_id)
            return
          }
          if (next.has(order.source_id)) {
            return
          }
          if (next.size >= MAX_BATCH_ITEMS) {
            overflow = true
            return
          }
          next.set(order.source_id, order)
        })
        if (overflow) {
          message.warning(`最多选择 ${MAX_BATCH_ITEMS} 笔订单，超出部分未加入`)
        }
        return next
      })
    },
    [isSelectable],
  )

  const clearSelection = useCallback(() => setSelected(new Map()), [])

  const handleExport = useCallback(async () => {
    setExporting(true)
    try {
      const { blob, partial } = await downloadOmsOrdersCsv({        status,
        payment_status: paymentStatus,
        date_from: params.date_from,
        date_to: params.date_to,
      })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'oms-orders.csv'
      link.click()
      window.URL.revokeObjectURL(url)
      if (partial) {
        message.warning('导出已完成，但部分订单来源暂不可用：当前文件不是完整订单数据')
      } else {
        message.success('导出成功')
      }
    } catch (err) {
      if (err instanceof ApiError) {
        // The backend answers with a structured detail object; showing the raw
        // value turned into `[object Object]`, so the readable message from
        // ApiError is appended instead. The status-specific wording stays.
        const code = batchErrorCode(err)
        const suffix =
          err.message && err.message !== `导出失败（HTTP ${err.status}）`
            ? `（${err.message}）`
            : ''
        if (err.status === 400) {
          message.error(`导出超出上限${suffix}`)
        } else if (err.status === 403) {
          message.error(`无权导出（需要 operator 角色或对应 Workspace 权限）${suffix}`)
        } else if (err.status === 503) {
          message.error(`两个订单来源均不可用，暂时无法导出${suffix}`)
        } else if (code) {
          message.error(`${code}：${err.message}`)
        } else {
          message.error(err.message)
        }
      } else {
        message.error('导出失败')
      }
    } finally {
      setExporting(false)
    }
  }, [status, paymentStatus, params.date_from, params.date_to])

  const openDetail = useCallback(async (row: OmsOrder) => {
    setDetail(row)
    setDetailOpen(true)
  }, [])

  const columns: ColumnsType<OmsOrder> = [
    {
      title: '订单号',
      dataIndex: 'order_number',
      key: 'order_number',
      render: (value: string, row) => (
        <a onClick={() => void openDetail(row)}>{value}</a>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source_type',
      key: 'source_type',
      width: 80,
      render: (value: OmsSourceType) => (
        <Tag color={value === 'b2c_order' ? 'blue' : 'purple'}>{SOURCE_LABEL[value]}</Tag>
      ),
    },
    { title: '渠道', dataIndex: 'channel', key: 'channel', width: 120 },
    { title: '国家', dataIndex: 'country', key: 'country', width: 70, render: (v: string | null) => v ?? '—' },
    {
      title: '金额',
      dataIndex: 'total',
      key: 'total',
      width: 130,
      align: 'right',
      render: (value: string, row) => formatMoney(value, row.currency),
    },
    {
      title: '订单状态',
      dataIndex: 'order_status',
      key: 'order_status',
      width: 150,
      render: (value: string, row) => (
        <StatusTag value={value} raw={row.order_status_raw} derived={row.order_status_derived} />
      ),
    },
    {
      title: '支付状态',
      dataIndex: 'payment_status',
      key: 'payment_status',
      width: 150,
      render: (value: string, row) => (
        <StatusTag value={value} raw={row.payment_status_raw} derived={row.payment_status_derived} />
      ),
    },
    {
      title: '履约状态',
      dataIndex: 'fulfillment_status',
      key: 'fulfillment_status',
      width: 150,
      render: (value: string, row) => (
        <StatusTag
          value={value}
          raw={row.fulfillment_status_raw}
          derived={row.fulfillment_status_derived}
        />
      ),
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 160,
      render: (value: string) => dayjs(value).format('YYYY-MM-DD HH:mm'),
    },
  ]

  if (disabled) {
    return (
      <Card>
        <Empty
          description={
            <Space direction="vertical">
              <Title level={5}>统一订单视图未启用</Title>
              <Text type="secondary">
                OMS 只读视图当前已关闭（OMS_READ_ENABLED=false）。启用后才能查看统一订单列表。
              </Text>
            </Space>
          }
        />
      </Card>
    )
  }

  return (
    <Card>
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <Space wrap align="center" style={{ justifyContent: 'space-between', width: '100%' }}>
          <Space wrap>
            <Title level={4} style={{ margin: 0 }}>
              统一订单
            </Title>
            {data ? <Badge count={data.total} showZero color="blue" /> : null}
          </Space>
          <Space wrap>
            <Select
              allowClear
              placeholder="订单状态"
              style={{ width: 140 }}
              options={STATUS_OPTIONS}
              value={status}
              onChange={(v) => {
                setPage(1)
                setStatus(v)
              }}
            />
            <Select
              allowClear
              placeholder="支付状态"
              style={{ width: 150 }}
              options={PAYMENT_OPTIONS}
              value={paymentStatus}
              onChange={(v) => {
                setPage(1)
                setPaymentStatus(v)
              }}
            />
            <RangePicker
              value={range}
              onChange={(v) => {
                setPage(1)
                setRange(v && v[0] && v[1] ? [v[0], v[1]] : null)
              }}
            />
            <Button icon={<ReloadOutlined />} onClick={() => void load()}>
              刷新
            </Button>
            <Button
              disabled={selected.size === 0}
              onClick={() => setBatchOpen(true)}
            >
              批量变更{selected.size > 0 ? `（${selected.size}）` : ''}
            </Button>
            <Button onClick={() => navigate('/oms/batches')}>批次记录</Button>
            {selected.size > 0 ? (
              <Button type="link" onClick={clearSelection}>
                清空选择
              </Button>
            ) : null}
            <Button
              type="primary"
              icon={<DownloadOutlined />}
              loading={exporting}
              onClick={() => void handleExport()}
            >
              导出 CSV
            </Button>
          </Space>
        </Space>

        {error ? <Alert type="error" showIcon message={error} /> : null}
        {data?.partial ? (
          <Alert
            type="warning"
            showIcon
            message="部分来源暂不可用"
            description={`当前仅返回可用来源的订单：${Object.entries(data.source_errors)
              .map(([k, v]) => `${k}(${v})`)
              .join(', ')}`}
          />
        ) : null}

        <Spin spinning={loading}>
          <Table
            rowKey="order_key"
            size="middle"
            columns={columns}
            dataSource={data?.items ?? []}
            scroll={{ x: 1200 }}
            rowSelection={{
              selectedRowKeys: Array.from(selected.keys()).map((id) => `b2c_order:${id}`),
              getCheckboxProps: (record) => ({
                disabled: !isSelectable(record),
                title: isSelectable(record) ? undefined : 'B2B 订单不支持批量变更',
              }),
              onSelect: (record, checked) => toggleMany([record], checked),
              onSelectAll: (checked, _rows, changeRows) =>
                toggleMany(changeRows, checked),
            }}
            pagination={{
              current: page,
              pageSize: PAGE_SIZE,
              total: data?.total ?? 0,
              showSizeChanger: false,
              onChange: setPage,
            }}
          />
        </Spin>
      </Space>

      <Modal
        open={detailOpen}
        onCancel={() => setDetailOpen(false)}
        footer={null}
        width={760}
        title={detail ? `订单详情 · ${detail.order_number}` : '订单详情'}
      >
        {detail ? (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Descriptions column={2} size="small" bordered>
              <Descriptions.Item label="来源">
                <Tag color={detail.source_type === 'b2c_order' ? 'blue' : 'purple'}>
                  {SOURCE_LABEL[detail.source_type]}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="渠道">{detail.channel}</Descriptions.Item>
              <Descriptions.Item label="国家">{detail.country ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="币种">{detail.currency}</Descriptions.Item>
              <Descriptions.Item label="金额合计">
                {formatMoney(detail.total, detail.currency)}
              </Descriptions.Item>
              <Descriptions.Item label="小计">
                {formatMoney(detail.subtotal, detail.currency)}
              </Descriptions.Item>
              <Descriptions.Item label="运费">{formatMoney(detail.shipping_total, detail.currency)}</Descriptions.Item>
              <Descriptions.Item label="优惠">{formatMoney(detail.discount_total, detail.currency)}</Descriptions.Item>
              <Descriptions.Item label="客户引用">{detail.customer_ref ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="运单号">{detail.tracking_number ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="创建时间">
                {dayjs(detail.created_at).format('YYYY-MM-DD HH:mm:ss')}
              </Descriptions.Item>
              <Descriptions.Item label="更新时间">
                {dayjs(detail.updated_at).format('YYYY-MM-DD HH:mm:ss')}
              </Descriptions.Item>
            </Descriptions>

            <Descriptions column={3} size="small" bordered title="三维规范状态">
              <Descriptions.Item label="订单">
                <StatusTag
                  value={detail.order_status}
                  raw={detail.order_status_raw}
                  derived={detail.order_status_derived}
                />
              </Descriptions.Item>
              <Descriptions.Item label="支付">
                <StatusTag
                  value={detail.payment_status}
                  raw={detail.payment_status_raw}
                  derived={detail.payment_status_derived}
                />
              </Descriptions.Item>
              <Descriptions.Item label="履约">
                <StatusTag
                  value={detail.fulfillment_status}
                  raw={detail.fulfillment_status_raw}
                  derived={detail.fulfillment_status_derived}
                />
              </Descriptions.Item>
            </Descriptions>

            {detail.mapping_warnings.length > 0 ? (
              <Alert
                type="info"
                showIcon
                message="状态映射提示"
                description={
                  <Space direction="vertical" size={2}>
                    {detail.mapping_warnings.map((w) => (
                      <Text key={w} type="secondary">
                        {w}
                      </Text>
                    ))}
                  </Space>
                }
              />
            ) : null}

            <Text type="secondary">mapping_version: {detail.mapping_version}</Text>
          </Space>
        ) : null}
      </Modal>
      <BatchOperationPanel
        open={batchOpen}
        orders={Array.from(selected.values())}
        onClose={() => setBatchOpen(false)}
        onFinished={() => {
          clearSelection()
          void load()
        }}
      />
    </Card>
  )
}
