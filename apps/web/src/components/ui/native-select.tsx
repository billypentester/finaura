import * as React from "react"
import { cn } from "cn"

import { fieldClassName } from "./input"

function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(fieldClassName, "h-8 w-auto py-1 pr-7", className)}
      {...props}
    />
  )
}

export { NativeSelect }
