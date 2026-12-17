import { useEffect, useState } from "react";
import { API_BASE_URL } from "@/services/api";

interface ImageViewerProps {
  fileId: string;
}

/** 图片预览：结构展示由通用 StructureView 负责，这里只做渲染预览。 */
export function ImageViewer({ fileId }: ImageViewerProps) {
  const [objectUrl, setObjectUrl] = useState("");

  useEffect(() => {
    let url = "";
    setObjectUrl("");
    fetch(`${API_BASE_URL}/file/${fileId}/raw`)
      .then(async (res) => {
        if (res.ok) {
          const blob = await res.blob();
          url = URL.createObjectURL(blob);
          setObjectUrl(url);
        }
      })
      .catch(() => {});

    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [fileId]);

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel flex flex-col flex-1 min-h-0">
      <div className="flex-1 min-h-0 overflow-auto bg-background/40">
        <div className="w-full h-full flex items-center justify-center p-2">
          {objectUrl ? (
            <img
              src={objectUrl}
              alt="图片预览"
              className="object-contain max-w-full max-h-full"
            />
          ) : (
            <p className="text-sm text-muted-foreground">无法加载图片</p>
          )}
        </div>
      </div>
    </div>
  );
}
