import { useEffect, useRef } from "react";
import type { RefObject } from "react";

interface WheelPagingOptions {
  canPrev: boolean;
  canNext: boolean;
  onPrev: () => void;
  onNext: () => void;
}

/**
 * 鼠标滚轮翻页：一次连续手势最多翻一页（避免惯性连翻），
 * 滚到首页/末页后不再拦截，让页面正常滚动。
 * 需要 preventDefault，故用原生非 passive 监听，而不是 React 的 onWheel。
 */
export function useWheelPaging(
  ref: RefObject<HTMLElement | null>,
  options: WheelPagingOptions,
  /** 目标元素发生变化时传入新值，用于重新绑定监听（例如卡片在加载态/数据态间切换） */
  attachKey?: unknown
) {
  // 始终读取最新的判定与回调，避免因为依赖变化反复解绑重绑打断手势判定
  const latest = useRef(options);
  latest.current = options;

  // 手势状态放在 ref 里：卡片在加载态/数据态间切换会重新绑定监听，状态需跨绑定保留，
  // 否则每次翻页后的新滚动事件都会被当成新手势而连续翻页
  const gesture = useRef({ lastEventAt: 0, used: false });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const handleWheel = (event: WheelEvent) => {
      if (event.ctrlKey) return;
      // deltaMode=1 表示以「行」为单位，换算成像素后统一阈值
      const deltaY = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
      if (Math.abs(deltaY) < 8 || Math.abs(deltaY) < Math.abs(event.deltaX)) return;

      const now = performance.now();
      // 滚动间隔超过 260ms 视为新手势
      if (now - gesture.current.lastEventAt > 260) gesture.current.used = false;
      gesture.current.lastEventAt = now;

      const { canPrev, canNext, onPrev, onNext } = latest.current;
      const goNext = deltaY > 0;
      const allowed = goNext ? canNext : canPrev;

      if (gesture.current.used) {
        if (allowed) event.preventDefault();
        return;
      }
      if (!allowed) return;

      gesture.current.used = true;
      event.preventDefault();
      if (goNext) onNext();
      else onPrev();
    };

    el.addEventListener("wheel", handleWheel, { passive: false });
    return () => el.removeEventListener("wheel", handleWheel);
  }, [ref, attachKey]);
}
