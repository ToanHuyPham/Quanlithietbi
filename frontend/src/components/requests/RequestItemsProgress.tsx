"use client";

import { Progress, Space, Typography } from "antd";

import type { DeviceModel, RequestItem } from "@/api/types";

type Item = NonNullable<RequestItem["items"]>[number];

/**
 * Từng dòng trong yêu cầu: tên model, thanh tiến độ "đã cấp X/Y"
 * và (nếu truyền `available`) "kho còn Z" để Admin biết có cấp được không.
 */
export function RequestItemsProgress({
  items,
  models,
  available,
}: {
  items: Item[];
  models: Map<string, DeviceModel>;
  /** model_id -> số lượng còn trong kho (vật tư: tồn kho; tài sản: số máy IN_STOCK) */
  available?: Map<string, number>;
}) {
  return (
    <Space direction="vertical" size={4} style={{ width: "100%" }}>
      {items.map((item) => {
        const percent = Math.round((item.quantity_fulfilled / item.quantity_requested) * 100);
        const stock = available?.get(item.model_id);
        return (
          <div key={item.id}>
            <Space size={6} wrap>
              <Typography.Text>{models.get(item.model_id)?.name ?? "Model"}</Typography.Text>
              <Typography.Text type="secondary">
                đã cấp {item.quantity_fulfilled}/{item.quantity_requested}
              </Typography.Text>
              {stock !== undefined ? (
                <Typography.Text type={stock > 0 ? "success" : "danger"} style={{ fontSize: 12 }}>
                  · kho còn {stock}
                </Typography.Text>
              ) : null}
            </Space>
            <Progress
              percent={percent}
              size="small"
              status={percent >= 100 ? "success" : "active"}
              showInfo={false}
              style={{ margin: 0 }}
            />
          </div>
        );
      })}
    </Space>
  );
}
