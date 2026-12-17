import { api } from './api.js'

export async function fetchManagedUsers() {
  const { data } = await api.get('users/')
  return data
}

export async function createManagedUser(user) {
  const { data } = await api.post('users/', user)
  return data
}

export async function updateManagedUser(userId, changes) {
  const { data } = await api.patch(`users/${userId}/`, changes)
  return data
}
