import { Injectable } from '@angular/core';
import { ServerFrame, parseServerFrame } from './gameplay.protocol';

export interface GameplaySocketHandlers {
  readonly open: () => void;
  readonly frame: (frame: ServerFrame) => void;
  readonly invalidFrame: () => void;
  readonly close: () => void;
}

@Injectable({ providedIn: 'root' })
export class GameplayWebsocketService {
  private socket?: WebSocket;
  private generation = 0;

  connect(tableId: string, ticket: string, handlers: GameplaySocketHandlers): void {
    this.disconnect();
    const generation = ++this.generation;
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const url = `${scheme}//${location.host}/ws/tables/${encodeURIComponent(tableId)}?ticket=${encodeURIComponent(ticket)}`;
    const socket = new WebSocket(url);
    this.socket = socket;
    socket.onopen = () => { if (generation === this.generation) handlers.open(); };
    socket.onmessage = (event) => {
      if (generation !== this.generation || typeof event.data !== 'string') return;
      const frame = parseServerFrame(event.data);
      if (frame) handlers.frame(frame);
      else handlers.invalidFrame();
    };
    socket.onerror = () => { /* close is the authoritative terminal callback */ };
    socket.onclose = () => { if (generation === this.generation) handlers.close(); };
  }

  send(frame: Record<string, unknown>): boolean {
    if (this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(JSON.stringify(frame));
    return true;
  }

  disconnect(): void {
    this.generation += 1;
    const socket = this.socket;
    this.socket = undefined;
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000, 'route exit');
  }
}
