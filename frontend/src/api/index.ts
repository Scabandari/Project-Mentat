// App-facing API: generated endpoints plus cache-invalidation rules codegen can't infer.
// Import hooks from here, not from ./generated.
import { mentatApi } from './generated'

export const api = mentatApi.enhanceEndpoints({
  endpoints: {
    answerProblem: { invalidatesTags: ['study', 'catalog'] },
    endSession: { invalidatesTags: ['study', 'catalog'] },
    updateSettings: {
      invalidatesTags: ['me'],
      // Optimistic: settings toggles (e.g. the study timer) should flip instantly.
      async onQueryStarted({ settingsIn }, { dispatch, queryFulfilled }) {
        const patch = dispatch(
          mentatApi.util.updateQueryData('getSettings', undefined, (draft) => {
            for (const [k, v] of Object.entries(settingsIn)) {
              if (v !== null && v !== undefined) Object.assign(draft, { [k]: v })
            }
          }),
        )
        queryFulfilled.catch(patch.undo)
      },
    },
  },
})

export * from './generated'
