import { computed, ref, shallowRef } from "vue";

export interface QueryState<T> {
  data: ReturnType<typeof shallowRef<T | null>>;
  loading: ReturnType<typeof ref<boolean>>;
  error: ReturnType<typeof ref<string>>;
  refresh: () => Promise<void>;
}

/**
 * 服务端数据的统一封装：一个页面一个实例，列表与详情都不进 Pinia（frontend/AGENTS.md §7）。
 * 并发场景下用请求序号丢弃旧响应，避免快速切换时旧数据覆盖新数据。
 */
export function useQuery<T>(fetcher: () => Promise<T>) {
  const data = shallowRef<T | null>(null);
  const loading = ref(false);
  const error = ref("");
  let issued = 0;

  async function refresh(): Promise<void> {
    const ticket = ++issued;
    loading.value = true;
    error.value = "";
    try {
      const value = await fetcher();
      if (ticket === issued) {
        data.value = value;
      }
    } catch (cause) {
      if (ticket === issued) {
        error.value = cause instanceof Error ? cause.message : "请求失败";
      }
    } finally {
      if (ticket === issued) {
        loading.value = false;
      }
    }
  }

  return { data, loading, error, refresh, isEmpty: computed(() => data.value === null) };
}