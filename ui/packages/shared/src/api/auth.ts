import { request } from './request'
import type { TokenData, CurrentUser, LoginProviders } from '../types/auth'

export function getLoginProviders(): Promise<LoginProviders> {
  return request<LoginProviders>('/api/v1/auth/providers', { silent: true })
}

export function getOidcAuthorizeUrl(
  redirectUri: string,
): Promise<{ authorize_url: string }> {
  return request<{ authorize_url: string }>('/api/v1/auth/login/oidc/authorize', {
    params: { redirect_uri: redirectUri },
    silent: true,
  })
}

export function loginOidc(code: string, state: string): Promise<TokenData> {
  return request<TokenData>('/api/v1/auth/login/oidc', {
    method: 'POST',
    body: { code, state },
    silent: true,
  })
}

export function loginOAuth2(code: string): Promise<TokenData> {
  return request<TokenData>('/api/v1/auth/login/oauth2', {
    method: 'POST',
    body: { code },
    silent: true,
  })
}

export function loginTicket(ticket: string): Promise<TokenData> {
  return request<TokenData>('/api/v1/auth/login/ticket', {
    method: 'POST',
    body: { ticket },
    silent: true,
  })
}

export function getMe(): Promise<CurrentUser> {
  return request<CurrentUser>('/api/v1/auth/me')
}
