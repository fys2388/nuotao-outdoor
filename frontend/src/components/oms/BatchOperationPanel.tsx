/**
 * Batch status operation panel (Phase 1-B3-D, D-1 and D-2).
 *
 * Two phases in one modal: the confirmation form, then the result. The form
 * cannot submit without the explicit "I confirm" checkbox, and the submit button
 * is disabled while a request is in flight so a double click cannot fire twice.
 *
 * The result view shows all five states. `uncertain` deliberately has no retry
 * action: the backend refuses it, because an unknown commit outcome has to be
 * verified before anything runs again.
 */
import { useCallback, useMemo, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ApiError } from '../../api/client'
import {
  BATCH_ERROR_CODES,
  MAX_BATCH_ITEMS,
  batchErrorCode,
  batchTransitionOrders,
  type BatchDimension,
  type BatchItemOutcome,
  type BatchItemResult,
  type BatchStatusOut,
  type OmsOrder,
} from '../../api/oms'
import {
  batchRequestSignature,
  clearPendingBatchKey,
  resolveBatchKey,
  startNewBatch,
} from '../../hooks/useBatchKey'

const { Text } = Typography

export const ORDER_STATUS_OPTIONS = [
  'created',
  'confirmed',
  'fulfilling',
  'shipped',
  'delivered',
  'cancelled',
  'refunded',
  'failed',
  'unknown',
].map((value) => ({ value, label: value }))

const OUTCOME_META: Record<
  BatchItemOutcome,
  { label: string; color: string; hint?: string }
> = {
  success: { label: '成功', color: 'green' },
  failed: { label: '失败', color: 'red' },
  uncertain: {
    label: '结果未知',
    color: 'orange',
    hint: '提交结果未知，请先核实原操作是否生效，不得重试',
  },
  skipped: { label: '跳过', color: 'default', hint: '批次内重复订单' },
}

interface BatchOperationPanelProps {
  open: boolean
  /** Selected orders; every entry must be an internal B2C order. */
  orders: OmsOrder[]
  onClose: () => void
  onFinished: () => void
}

interface FormValues {
  dimension: BatchDimension
  targetStatus: string
  expectedCurrentStatus?: string | null
  reason?: string
  confirmed?: boolean
}

export default function BatchOperationPanel({
  open,
  orders,
  onClose,
  onFinished,
}: BatchOperationPanelProps) {
  const [form] = Form.useForm<FormValues>()
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<BatchStatusOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [keyConflict, setKeyConflict] = useState(false)

  const numberById = useMemo(() => {
    const map = new Map<string, string>()
    orders.forEach((order) => map.set(order.source_id, order.order_number))
    return map
  }, [orders])

  const reset = useCallback(() => {
    form.resetFields()
    setResult(null)
    setError(null)
    setKeyConflict(false)
    setSubmitting(false)
  }, [form])

  const handleClose = useCallback(() => {
    if (submitting) {
      return
    }
    reset()
    onClose()
  }, [onClose, reset, submitting])

  const submit = useCallback(
    async (values: FormValues, forceNewBatch: boolean) => {
      if (orders.length === 0) {
        return
      }
      setSubmitting(true)
      setError(null)

      const orderIds = orders.map((order) => order.source_id)
      const signature = batchRequestSignature({
        orderIds,
        dimension: values.dimension,
        targetStatus: values.targetStatus,
        expectedCurrentStatus: values.expectedCurrentStatus,
        reason: values.reason,
      })

      // A stored key for a different request must not be reused silently, so a
      // conflict asks first; forceNewBatch is the user's answer to that prompt.
      let key: string
      if (forceNewBatch) {
        key = startNewBatch(signature)
      } else {
        const resolution = resolveBatchKey(signature)
        if (resolution.status === 'conflict') {
          setKeyConflict(true)
          setSubmitting(false)
          return
        }
        key = resolution.key
      }
      setKeyConflict(false)

      try {
        const response = await batchTransitionOrders(
          {
            items: orderIds.map((orderId) => ({ order_id: orderId })),
            dimension: values.dimension,
            target_status: values.targetStatus,
            expected_current_status: values.expectedCurrentStatus ?? null,
            reason: values.reason ?? null,
          },
          key,
        )
        setResult(response)
        // The batch reached a final state, so its key must not be reused.
        clearPendingBatchKey()
        onFinished()
      } catch (cause) {
        const code = batchErrorCode(cause)
        if (code === BATCH_ERROR_CODES.idempotencyKeyReused) {
          // The key already described a different request; only a new key can
          // proceed, and the user has to say so explicitly.
          setKeyConflict(true)
          setError('该批次身份已被用于其他请求，无法继续。请放弃旧批次后重新提交。')
        } else if (code === BATCH_ERROR_CODES.invalidBatchKey) {
          clearPendingBatchKey()
          setError('批次标识无效，请重新开始一次批量操作。')
        } else if (cause instanceof ApiError) {
          // The request may or may not have reached the backend, so the key is
          // deliberately kept: retrying under the same key is what stops the
          // same batch from being applied twice.
          setError(
            `${cause.message}（网络或服务异常，重试将复用同一批次身份）`,
          )
        } else {
          setError('批量操作失败，请重试。')
        }
      } finally {
        setSubmitting(false)
      }
    },
    [onFinished, orders],
  )

  const itemColumns: ColumnsType<BatchItemResult> = [
    {
      title: '订单',
      dataIndex: 'order_id',
      render: (orderId: string) => numberById.get(orderId) ?? orderId,
    },
    {
      title: '结果',
      dataIndex: 'outcome',
      render: (outcome: BatchItemOutcome) => (
        <Tag color={OUTCOME_META[outcome].color}>{OUTCOME_META[outcome].label}</Tag>
      ),
    },
    {
      title: '状态变化',
      render: (_, row) =>
        row.from_status || row.to_status
          ? `${row.from_status ?? '—'} → ${row.to_status ?? '—'}`
          : '—',
    },
    {
      title: '错误码',
      dataIndex: 'error_code',
      render: (code: string | null) => code ?? '—',
    },
    {
      title: 'HTTP',
      dataIndex: 'http_status',
      render: (status: number | null) => status ?? '—',
    },
    {
      title: '可重提',
      dataIndex: 'retryable',
      render: (retryable: boolean, row) =>
        // `uncertain` never offers a retry, whatever the flag says.
        row.outcome === 'uncertain' ? (
          <Text type="warning">需人工核实</Text>
        ) : retryable ? (
          '是'
        ) : (
          '否'
        ),
    },
  ]

  const notExecuted = result ? result.total - result.processed : 0

  return (
    <Modal
      open={open}
      title="批量变更订单状态"
      onCancel={handleClose}
      footer={null}
      width={820}
      maskClosable={!submitting}
      closable={!submitting}
      destroyOnClose
    >
      {result === null ? (
        <Form
          form={form}
          layout="vertical"
          initialValues={{ dimension: 'order' }}
          onFinish={(values) => void submit(values, false)}
        >
          <Descriptions column={1} size="small" bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="已选订单">{orders.length} 笔</Descriptions.Item>
            <Descriptions.Item label="上限">
              {MAX_BATCH_ITEMS} 笔（超出需分批）
            </Descriptions.Item>
          </Descriptions>

          <Form.Item
            name="dimension"
            label="状态维度"
            rules={[{ required: true, message: '请选择状态维度' }]}
          >
            <Select
              options={[
                { value: 'order', label: '订单状态' },
                { value: 'payment', label: '支付状态' },
                { value: 'fulfillment', label: '履约状态' },
              ]}
            />
          </Form.Item>

          <Form.Item
            name="targetStatus"
            label="目标状态"
            rules={[{ required: true, message: '请选择目标状态' }]}
          >
            <Select options={ORDER_STATUS_OPTIONS} showSearch />
          </Form.Item>

          <Form.Item name="expectedCurrentStatus" label="期望当前状态（可选）">
            <Select allowClear options={ORDER_STATUS_OPTIONS} showSearch />
          </Form.Item>

          <Form.Item name="reason" label="变更原因（可选）">
            <Input.TextArea rows={2} maxLength={2000} showCount placeholder="说明本次批量变更的原因" />
          </Form.Item>

          {keyConflict ? (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 12 }}
              message="检测到未完成的批次"
              description={
                <>
                  <div>
                    当前选择的订单或目标状态与上次未完成的批次不同。继续将放弃本地保存的批次标识并生成新的标识。
                  </div>
                  <div style={{ marginTop: 6 }}>
                    放弃旧标识<b>不会撤销后端已经执行或仍在执行的旧批次</b>。
                    旧批次的真实结果需要到批次记录中核实，请不要把这里的操作理解为取消。
                  </div>
                </>
              }
              action={
                <Button
                  size="small"
                  onClick={() => void form.validateFields().then((v) => submit(v, true))}
                >
                  放弃旧批次并提交
                </Button>
              }
            />
          ) : null}

          {error ? (
            <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />
          ) : null}

          <Form.Item
            name="confirmed"
            valuePropName="checked"
            rules={[
              {
                validator: (_, value) =>
                  value === true
                    ? Promise.resolve()
                    : Promise.reject(new Error('必须确认后才能提交')),
              },
            ]}
          >
            <Checkbox>
              我确认这些订单都将变更为所选目标状态
            </Checkbox>
          </Form.Item>

          <Space>
            <Button onClick={handleClose} disabled={submitting}>
              取消
            </Button>
            <Button type="primary" htmlType="submit" loading={submitting}>
              提交
            </Button>
          </Space>
        </Form>
      ) : (
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          {result.aborted ? (
            <Alert
              type="error"
              showIcon
              message="批次已中止"
              description={`中止原因：${result.abort_reason ?? '未提供'}`}
            />
          ) : null}

          <Descriptions column={3} size="small" bordered>
            <Descriptions.Item label="成功">{result.succeeded}</Descriptions.Item>
            <Descriptions.Item label="失败">{result.failed}</Descriptions.Item>
            <Descriptions.Item label="结果未知">{result.uncertain}</Descriptions.Item>
            <Descriptions.Item label="跳过">{result.skipped}</Descriptions.Item>
            <Descriptions.Item label="未执行">{notExecuted}</Descriptions.Item>
            <Descriptions.Item label="批次标识">{result.batch_id}</Descriptions.Item>
          </Descriptions>

          {result.uncertain > 0 ? (
            <Alert
              type="warning"
              showIcon
              message={`${result.uncertain} 笔结果未知`}
              description="这些订单的提交结果无法确认。请先核实是否已生效，不要重复提交。"
            />
          ) : null}

          <Table
            rowKey="order_id"
            size="small"
            columns={itemColumns}
            dataSource={result.items}
            pagination={false}
            scroll={{ y: 320 }}
          />

          <Space>
            <Button type="primary" onClick={handleClose}>
              完成
            </Button>
          </Space>
        </Space>
      )}
    </Modal>
  )
}
