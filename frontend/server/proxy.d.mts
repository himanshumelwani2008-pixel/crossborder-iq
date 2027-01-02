import type { IncomingMessage, ServerResponse } from "node:http";

export interface BffConfig { backend: URL; timeoutMs: number; key: string }
export type Handler = (req: IncomingMessage, res: ServerResponse, next?: () => void) => void;
export const API_PREFIX: string;
export function loadConfig(env?: Record<string, string | undefined>): BffConfig;
export function createProxy(config?: BffConfig): Handler;
export function statusHandler(config: BffConfig): Handler;
