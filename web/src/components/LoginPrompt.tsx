import { Modal, Input, Button, Alert } from '@arco-design/web-react';
import { useState } from 'react';

interface Props {
  open: boolean;
  onClose: () => void;
  onStart: (name: string) => void;
  onFinish: () => void;
  waiting: boolean;
}

/** 登录对话框。
 *
 * 与 Tk 版是同一个流程：先给本地账号起个名字 → 弹出有头浏览器任其登录 →
 * 用户回来点「登录完成，保存会话」才落盘。**必须强调先点保存再关浏览器**：
 * 先关浏览器会读不到会话，程序会明确报错而不是把旧会话错存成新账号。
 */
export function LoginPrompt({ open, onClose, onStart, onFinish, waiting }: Props) {
  const [name, setName] = useState('');
  const [error, setError] = useState('');

  const start = () => {
    const n = name.trim();
    if (!n) { setError('请填写本地账号名称'); return; }
    if (/[\\/:*?"<>|]/.test(n)) { setError('名称里不能有 \\ / : * ? " < > |'); return; }
    if (n.toLowerCase() === 'state') { setError('「state」是保留名，换一个'); return; }
    setError('');
    onStart(n);
  };

  return (
    <Modal
      title={waiting ? '请在浏览器中完成登录' : '登录 / 新建账号'}
      visible={open}
      onCancel={() => { onClose(); setName(''); }}
      footer={null}
      autoFocus={false}
    >
      {!waiting ? (
        <>
          <p style={{ color: 'var(--c-ink-soft)', fontSize: 13, marginTop: 0 }}>
            本地账号名称只用来区分多个番茄账号，不是番茄笔名。
          </p>
          <Input
            placeholder="如：作家A"
            value={name}
            onChange={setName}
            onPressEnter={start}
          />
          {error && (
            <Alert style={{ marginTop: 8 }} type="error" content={error} />
          )}
          <div style={{ marginTop: 14, display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <Button onClick={onClose}>取消</Button>
            <Button type="primary" onClick={start}>打开登录页</Button>
          </div>
        </>
      ) : (
        <>
          <Alert
            type="warning"
            content="浏览器已经打开。登录完成后，请先点下面的按钮保存会话，再关闭浏览器。"
          />
          <p style={{ color: 'var(--c-ink-soft)', fontSize: 13 }}>
            如果先关了浏览器，会读不到会话，需要重新登录。
          </p>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <Button onClick={onClose}>取消登录</Button>
            <Button type="primary" onClick={onFinish}>登录完成，保存会话</Button>
          </div>
        </>
      )}
    </Modal>
  );
}
