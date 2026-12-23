import React from 'react'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import Modal from '../components/Modal'

describe('WP0 frontend test harness', () => {
  it('renders accessible Modal dialog with close button', () => {
    render(
      <Modal open={true} onClose={() => {}} title="Test Dialog">
        <p>Body content</p>
      </Modal>
    )
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /close test dialog/i })).toBeInTheDocument()
  })
})
