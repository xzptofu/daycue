import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatDialog } from '@angular/material/dialog';
import { TranslatePipe, TranslateService } from '@ngx-translate/core';
import { firstValueFrom } from 'rxjs';
import { DaycueService } from './daycue.service';
import { DialogConfirmComponent } from '../../ui/dialog-confirm/dialog-confirm.component';
import { IS_ELECTRON } from '../../app.constants';

interface Fragment {
  name: string;
  text: string;
  checked?: boolean;
}
interface ContextReply {
  error?: string;
  value?: { text?: string; boxes?: string[]; enabled?: boolean; parts?: Fragment[] };
}

export const combineContext = (draft: string, parts: Fragment[]): string => {
  const lines = draft.trim() ? draft.trim().split('\n') : [];
  const seen = new Set(lines.map((l) => l.trim()));
  for (const part of parts) {
    if (!part.checked) continue;
    const extra = part.text
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter((line) => {
        if (!line || seen.has(line) || line === '\u0060\u0060\u0060') return false;
        seen.add(line);
        return true;
      });
    if (extra.length) lines.push(...extra);
  }
  return lines.join('\n');
};

@Component({
  selector: 'daycue-context',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, MatButton, MatIcon, TranslatePipe],
  templateUrl: './daycue-context.component.html',
  styleUrls: ['./daycue-context.component.scss'],
})
export class DaycueContextComponent {
  readonly dc = inject(DaycueService);
  private readonly _dialog = inject(MatDialog);
  private readonly _i18n = inject(TranslateService);
  readonly open = signal(false);
  readonly message = signal('');
  readonly loading = signal(false);
  readonly parts = signal<Fragment[]>([]);
  readonly copied = signal(false);
  draft = '';
  enabled = false;
  selected = new Set<string>();
  get size(): number {
    return Array.from(this.draft.trim()).length;
  }
  get hasFiles(): boolean {
    return this.parts().some((p) => p.checked);
  }
  private async _read(action: string): Promise<ContextReply['value']> {
    if (!IS_ELECTRON || this.loading()) return;
    this.loading.set(true);
    this.message.set('');
    try {
      const reply = (await window.ea.daycue({
        action,
        source: 'native',
      })) as ContextReply;
      if (reply.error) this.message.set(reply.error);
      return reply.value;
    } catch {
      this.message.set('unavailable');
      return;
    } finally {
      this.loading.set(false);
    }
  }
  async edit(): Promise<void> {
    const profile = await this._read('memoryRead');
    if (!profile) return;
    this.draft = profile.text || '';
    this.enabled = !!profile.enabled;
    this.selected = new Set(profile.boxes || []);
    this.open.set(true);
  }
  close(): void {
    this.draft = '';
    this.enabled = false;
    this.selected.clear();
    this.parts.set([]);
    this.open.set(false);
    this.copied.set(false);
    this.message.set('');
  }
  async copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(this._i18n.instant('DAYCUE.memoryPrompt'));
      this.copied.set(true);
    } catch {
      this.message.set('copyError');
    }
  }
  async importFile(): Promise<void> {
    const value = await this._read('memoryPreview');
    if (value?.parts?.length) this.parts.set(value.parts);
  }
  append(): void {
    this.draft = combineContext(this.draft, this.parts());
    this.parts.set([]);
    this.message.set('');
  }
  choose(id: string, on: boolean): void {
    if (on) this.selected.add(id);
    else this.selected.delete(id);
  }
  async save(): Promise<void> {
    const account = this.dc.data()?.selection.uid;
    if (this.enabled && !(await this._confirm('memoryConsent'))) return;
    await this._apply('memorySave', {
      text: this.draft,
      enabled: this.enabled,
      boxes: [...this.selected],
      account,
      confirm: this.enabled,
    });
  }
  async remove(): Promise<void> {
    if (await this._confirm('memoryDeleteNote'))
      await this._apply('memoryDelete', { confirm: true });
  }
  async disable(): Promise<void> {
    await this._apply('memoryDisable', {});
  }
  private async _confirm(key: string): Promise<boolean> {
    return (
      (await firstValueFrom(
        this._dialog
          .open(DialogConfirmComponent, { data: { message: 'DAYCUE.' + key } })
          .afterClosed(),
      )) === true
    );
  }
  private async _apply(action: string, payload: Record<string, unknown>): Promise<void> {
    if (await this.dc.run(action, payload)) {
      this.close();
      this.message.set(
        action === 'memoryDelete'
          ? 'memoryDeleted'
          : action === 'memoryDisable'
            ? 'memoryStopped'
            : 'memorySaved',
      );
    } else this.message.set(this.dc.error() || 'unavailable');
  }
}
