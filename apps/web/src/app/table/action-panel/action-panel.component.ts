import { Component, input, output } from '@angular/core';
import { LegalAction } from '../table-view.model';
@Component({ selector: 'app-action-panel', templateUrl: './action-panel.component.html', styleUrl: './action-panel.component.scss' })
export class ActionPanelComponent {
  readonly notification = input.required<string>();
  readonly actions = input.required<readonly LegalAction[]>();
  readonly disabled = input(true);
  readonly preview = input(true);
  readonly selected = output<{ action: LegalAction; raiseTo?: number }>();
  protected raiseAmount = 0;

  protected choose(action: LegalAction): void {
    if (this.disabled()) return;
    if (action.type === 'raise') {
      const amount = this.raiseAmount || action.amount;
      if (amount < action.amount || (action.maximum !== undefined && amount > action.maximum)) return;
      this.selected.emit({ action, raiseTo: amount });
      return;
    }
    this.selected.emit({ action });
  }
}
