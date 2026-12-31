import { taskIdForMail } from './daycue.service';

describe('Daycue mail identity', () => {
  it('creates a stable identifier for retries without using the subject', () => {
    expect(taskIdForMail('a'.repeat(64))).toBe('dc_' + 'a'.repeat(32));
    expect(taskIdForMail('b'.repeat(64))).not.toBe(taskIdForMail('a'.repeat(64)));
  });
  it('rejects arbitrary task ids', () => {
    expect(() => taskIdForMail('INBOX_PROJECT')).toThrow();
  });
});
